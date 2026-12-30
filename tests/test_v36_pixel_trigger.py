"""Testes v3.6.0 (Feature 2.1): cores hex, PixelTrigger, wait_for_pixel e cleanup GDI."""

from __future__ import annotations

import ctypes
import threading
from typing import Any

import pytest

from macker.core.pixel_trigger import (
    color_distance_rgb,
    pixel_matches,
    resolve_pixel_coords,
    wait_for_pixel,
)
from macker.models import PixelCondition, TargetWindowConfig, hex_to_rgb, rgb_to_hex
from macker.native import win32_pixel
from macker.native.win32_pixel import CLR_INVALID, Win32PixelReader


class _FakeUser32:
    def __init__(self, *, hdc: int = 101) -> None:
        self._hdc = hdc
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def GetDC(self, hwnd: Any) -> int:
        self.calls.append(("GetDC", (hwnd,)))
        return self._hdc

    def ReleaseDC(self, hwnd: Any, hdc: int) -> int:
        self.calls.append(("ReleaseDC", (hwnd, hdc)))
        return 1


class _FakeGdi32:
    def __init__(
        self,
        *,
        pixel_value: int = 0x00336699,
        get_pixel_exc: Exception | None = None,
        mem_dc: int = 202,
        bmp: int = 303,
        old_obj: int = 404,
        bitblt_result: int = 1,
        bitblt_exc: Exception | None = None,
        get_dibits_result: int | None = None,
        get_dibits_exc: Exception | None = None,
        fill_bgra: bytes | None = None,
    ) -> None:
        self._pixel_value = pixel_value
        self._get_pixel_exc = get_pixel_exc
        self._mem_dc = mem_dc
        self._bmp = bmp
        self._old_obj = old_obj
        self._bitblt_result = bitblt_result
        self._bitblt_exc = bitblt_exc
        self._get_dibits_result = get_dibits_result
        self._get_dibits_exc = get_dibits_exc
        self._fill_bgra = fill_bgra
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def GetPixel(self, hdc: int, x: int, y: int) -> int:
        self.calls.append(("GetPixel", (hdc, x, y)))
        if self._get_pixel_exc is not None:
            raise self._get_pixel_exc
        return self._pixel_value

    def CreateCompatibleDC(self, hdc: int) -> int:
        self.calls.append(("CreateCompatibleDC", (hdc,)))
        return self._mem_dc

    def CreateCompatibleBitmap(self, hdc: int, w: int, h: int) -> int:
        self.calls.append(("CreateCompatibleBitmap", (hdc, w, h)))
        return self._bmp

    def SelectObject(self, hdc: int, obj: int) -> int:
        self.calls.append(("SelectObject", (hdc, obj)))
        return self._old_obj

    def BitBlt(
        self,
        dst: int,
        dx: int,
        dy: int,
        w: int,
        h: int,
        src: int,
        sx: int,
        sy: int,
        rop: int,
    ) -> int:
        self.calls.append(("BitBlt", (dst, dx, dy, w, h, src, sx, sy, rop)))
        if self._bitblt_exc is not None:
            raise self._bitblt_exc
        return self._bitblt_result

    def GetDIBits(
        self,
        hdc: int,
        bmp: int,
        start: int,
        lines: int,
        buf: Any,
        bmi_ptr: Any,
        usage: int,
    ) -> int:
        self.calls.append(("GetDIBits", (hdc, bmp, start, lines, usage)))
        if self._get_dibits_exc is not None:
            raise self._get_dibits_exc
        if self._fill_bgra is not None:
            ctypes.memmove(buf, self._fill_bgra, len(self._fill_bgra))
        if self._get_dibits_result is not None:
            return self._get_dibits_result
        return lines

    def DeleteObject(self, obj: int) -> int:
        self.calls.append(("DeleteObject", (obj,)))
        return 1

    def DeleteDC(self, hdc: int) -> int:
        self.calls.append(("DeleteDC", (hdc,)))
        return 1


class _SequencePixelReader:
    def __init__(self, values: list[tuple[int, int, int] | None | Exception]) -> None:
        self._values = list(values)
        self.calls: list[tuple[int, int]] = []

    def get_pixel_rgb(self, x: int, y: int) -> tuple[int, int, int] | None:
        self.calls.append((x, y))
        idx = min(len(self.calls) - 1, len(self._values) - 1)
        item = self._values[idx]
        if isinstance(item, Exception):
            raise item
        return item

    def capture_region_rgb(
        self, x: int, y: int, width: int, height: int
    ) -> bytes | None:
        return None


def test_rgb_to_hex_and_hex_to_rgb_roundtrip_and_strict_validation() -> None:
    assert rgb_to_hex(0, 0, 0) == "#000000"
    assert rgb_to_hex(255, 16, 171) == "#FF10AB"
    assert hex_to_rgb("#ff10ab") == (255, 16, 171)
    assert hex_to_rgb("00aaff") == (0, 170, 255)
    assert hex_to_rgb("  #123456  ") == (0x12, 0x34, 0x56)

    for bad_rgb in (
        (-1, 0, 0),
        (0, 256, 0),
        (0, 0, 300),
        (True, 0, 0),
        (0, False, 0),
        (1.0, 0, 0),
        ("0", 0, 0),
    ):
        with pytest.raises(ValueError):
            rgb_to_hex(*bad_rgb)  # type: ignore[arg-type]

    for bad_hex in ("", "#FFF", "12345", "1234567", "#GGGGGG", "##112233", 123, None):
        with pytest.raises(ValueError):
            hex_to_rgb(bad_hex)  # type: ignore[arg-type]


def test_color_distance_chebyshev_and_pixel_matches_modes() -> None:
    assert color_distance_rgb((10, 20, 30), (10, 20, 30)) == 0
    assert color_distance_rgb((10, 20, 30), (15, 12, 31)) == 8
    assert color_distance_rgb((0, 0, 0), (255, 128, 64)) == 255

    assert pixel_matches((100, 100, 100), (100, 100, 100), tolerance=0, match_mode="equal")
    assert not pixel_matches((101, 100, 100), (100, 100, 100), tolerance=0, match_mode="equal")
    assert pixel_matches((110, 90, 105), (100, 100, 100), tolerance=10, match_mode="equal")
    assert not pixel_matches((111, 100, 100), (100, 100, 100), tolerance=10, match_mode="equal")

    # tolerance é clampeada em [0..255]
    assert pixel_matches((0, 0, 0), (255, 255, 255), tolerance=999, match_mode="equal")
    assert not pixel_matches((1, 0, 0), (0, 0, 0), tolerance=-5, match_mode="equal")

    # match_mode="not_equal"
    assert not pixel_matches((100, 100, 100), (100, 100, 100), tolerance=0, match_mode="not_equal")
    assert pixel_matches((111, 100, 100), (100, 100, 100), tolerance=10, match_mode="not_equal")
    assert not pixel_matches((110, 100, 100), (100, 100, 100), tolerance=10, match_mode="not_equal")


def test_resolve_pixel_coords_relative_and_fallback() -> None:
    cond_abs = PixelCondition(x=40, y=60, color_hex="#FF0000", coord_mode="absolute")
    target = TargetWindowConfig(mode="window", hwnd=555, process_name="app.exe")
    assert resolve_pixel_coords(cond_abs, target, lambda _h: (100, 200)) == (40, 60)

    cond_rel = PixelCondition(
        x=40, y=60, color_hex="#FF0000", coord_mode="window_relative", rel_x=15, rel_y=25
    )
    assert resolve_pixel_coords(cond_rel, target, lambda _h: (100, 200)) == (115, 225)
    # Fallback quando origem é None, hwnd == 0 ou target ausente
    assert resolve_pixel_coords(cond_rel, target, lambda _h: None) == (40, 60)
    no_hwnd = TargetWindowConfig(mode="window", hwnd=0, process_name="app.exe")
    assert resolve_pixel_coords(cond_rel, no_hwnd, lambda _h: (100, 200)) == (40, 60)
    assert resolve_pixel_coords(cond_rel, None, lambda _h: (100, 200)) == (40, 60)


def test_wait_for_pixel_immediate_n_polls_timeout_and_zero_timeout() -> None:
    cond = PixelCondition(x=10, y=20, color_hex="#00FF00", tolerance=5)
    now = [0.0]

    def fake_clock() -> float:
        return now[0]

    def fake_wait(target: float, ev: threading.Event | None) -> bool:
        if ev is not None and ev.is_set():
            return False
        now[0] = max(now[0], target)
        return True

    # Match imediato
    r_imm = _SequencePixelReader([(0, 255, 0)])
    assert (
        wait_for_pixel(
            cond,
            timeout_ms=500,
            poll_interval_ms=50,
            pixel_reader=r_imm,
            clock=fake_clock,
            wait_fn=fake_wait,
        )
        == "matched"
    )
    assert len(r_imm.calls) == 1

    # Match após N polls (inclui None intermediário)
    r_poll = _SequencePixelReader([(0, 0, 0), None, (10, 10, 10), (3, 252, 2)])
    assert (
        wait_for_pixel(
            cond,
            timeout_ms=500,
            poll_interval_ms=50,
            pixel_reader=r_poll,
            clock=fake_clock,
            wait_fn=fake_wait,
        )
        == "matched"
    )
    assert len(r_poll.calls) == 4

    # Timeout com relógio constante (garante que não entra em loop infinito)
    r_to = _SequencePixelReader([(255, 0, 0)])
    assert (
        wait_for_pixel(
            cond,
            timeout_ms=120,
            poll_interval_ms=50,
            pixel_reader=r_to,
            clock=lambda: 10.0,
            wait_fn=lambda _t, _e: True,
        )
        == "timeout"
    )
    assert len(r_to.calls) == 4  # t=0, t=50, t=100, t=120

    # timeout_ms == 0 faz exatamente 1 leitura
    r_zero_hit = _SequencePixelReader([(0, 255, 0)])
    assert (
        wait_for_pixel(cond, timeout_ms=0, pixel_reader=r_zero_hit, clock=fake_clock, wait_fn=fake_wait)
        == "matched"
    )
    assert len(r_zero_hit.calls) == 1

    r_zero_miss = _SequencePixelReader([(0, 0, 255)])
    assert (
        wait_for_pixel(cond, timeout_ms=0, pixel_reader=r_zero_miss, clock=fake_clock, wait_fn=fake_wait)
        == "timeout"
    )
    assert len(r_zero_miss.calls) == 1


def test_wait_for_pixel_stop_event_none_and_reader_error() -> None:
    cond = PixelCondition(x=5, y=5, color_hex="#FFFFFF")

    # stop_event pré-setado
    ev_pre = threading.Event()
    ev_pre.set()
    r_pre = _SequencePixelReader([(255, 255, 255)])
    assert (
        wait_for_pixel(cond, pixel_reader=r_pre, stop_event=ev_pre) == "stopped"
    )
    assert r_pre.calls == []

    # stop_event disparado durante espera
    ev_mid = threading.Event()
    r_mid = _SequencePixelReader([(0, 0, 0)])

    def wait_and_stop(_target: float, ev: threading.Event | None) -> bool:
        if ev is not None:
            ev.set()
        return False

    assert (
        wait_for_pixel(
            cond,
            timeout_ms=5000,
            poll_interval_ms=50,
            pixel_reader=r_mid,
            stop_event=ev_mid,
            wait_fn=wait_and_stop,
        )
        == "stopped"
    )
    assert len(r_mid.calls) == 1

    # Reader sempre retornando None -> timeout
    r_none = _SequencePixelReader([None])
    assert (
        wait_for_pixel(
            cond,
            timeout_ms=60,
            poll_interval_ms=30,
            pixel_reader=r_none,
            clock=lambda: 0.0,
            wait_fn=lambda _t, _e: True,
        )
        == "timeout"
    )

    # Reader lançando exceção -> "error"
    r_err = _SequencePixelReader([RuntimeError("gdi boom")])
    assert wait_for_pixel(cond, timeout_ms=500, pixel_reader=r_err) == "error"


def test_win32_pixel_reader_get_pixel_and_guaranteed_release_dc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # COLORREF little-endian: 0x00BBGGRR -> (0x99, 0x66, 0x33)
    user32 = _FakeUser32(hdc=77)
    gdi32 = _FakeGdi32(pixel_value=0x00336699)
    reader = Win32PixelReader(gdi32_dll=gdi32, user32_dll=user32)
    assert reader.get_pixel_rgb(12, 34) == (0x99, 0x66, 0x33)
    assert user32.calls == [("GetDC", (None,)), ("ReleaseDC", (None, 77))]

    # CLR_INVALID -> None com ReleaseDC garantido
    user32_inv = _FakeUser32(hdc=88)
    gdi32_inv = _FakeGdi32(pixel_value=CLR_INVALID)
    reader_inv = Win32PixelReader(gdi32_dll=gdi32_inv, user32_dll=user32_inv)
    assert reader_inv.get_pixel_rgb(-99999, -99999) is None
    assert ("ReleaseDC", (None, 88)) in user32_inv.calls

    # Exceção em GetPixel -> propaga mas ReleaseDC SEMPRE é chamado
    user32_exc = _FakeUser32(hdc=99)
    gdi32_exc = _FakeGdi32(get_pixel_exc=RuntimeError("GetPixel failed"))
    reader_exc = Win32PixelReader(gdi32_dll=gdi32_exc, user32_dll=user32_exc)
    with pytest.raises(RuntimeError, match="GetPixel failed"):
        reader_exc.get_pixel_rgb(1, 2)
    assert user32_exc.calls == [("GetDC", (None,)), ("ReleaseDC", (None, 99))]

    # GetDC retorna 0 -> None sem ReleaseDC
    user32_zero = _FakeUser32(hdc=0)
    gdi32_zero = _FakeGdi32()
    reader_zero = Win32PixelReader(gdi32_dll=gdi32_zero, user32_dll=user32_zero)
    assert reader_zero.get_pixel_rgb(0, 0) is None
    assert user32_zero.calls == [("GetDC", (None,))]

    # Módulo sem DLLs (ex.: plataforma não-Windows) -> None
    monkeypatch.setattr(win32_pixel, "gdi32", None)
    monkeypatch.setattr(win32_pixel, "_default_user32", None)
    assert Win32PixelReader().get_pixel_rgb(0, 0) is None
    assert Win32PixelReader().capture_region_rgb(0, 0, 2, 2) is None


def test_win32_pixel_reader_capture_region_and_cleanup_on_errors() -> None:
    # Caso normal: 2x1 pixels BGRA -> RGB compactado
    bgra = bytes([10, 20, 30, 255, 200, 100, 50, 255])
    user32 = _FakeUser32(hdc=11)
    gdi32 = _FakeGdi32(mem_dc=22, bmp=33, old_obj=44, fill_bgra=bgra)
    reader = Win32PixelReader(gdi32_dll=gdi32, user32_dll=user32)
    assert reader.capture_region_rgb(0, 0, 2, 1) == bytes([30, 20, 10, 50, 100, 200])
    assert gdi32.calls[-3:] == [
        ("SelectObject", (22, 44)),
        ("DeleteObject", (33,)),
        ("DeleteDC", (22,)),
    ]
    assert user32.calls[-1] == ("ReleaseDC", (None, 11))

    # Dimensões inválidas não abrem DC
    user32_dim = _FakeUser32(hdc=12)
    gdi32_dim = _FakeGdi32()
    reader_dim = Win32PixelReader(gdi32_dll=gdi32_dim, user32_dll=user32_dim)
    assert reader_dim.capture_region_rgb(0, 0, 0, 5) is None
    assert reader_dim.capture_region_rgb(0, 0, 5, -1) is None
    assert user32_dim.calls == []

    # Exceção em BitBlt -> SelectObject restore, DeleteObject, DeleteDC e ReleaseDC chamados
    user32_bb = _FakeUser32(hdc=13)
    gdi32_bb = _FakeGdi32(
        mem_dc=23, bmp=34, old_obj=45, bitblt_exc=RuntimeError("BitBlt boom")
    )
    reader_bb = Win32PixelReader(gdi32_dll=gdi32_bb, user32_dll=user32_bb)
    with pytest.raises(RuntimeError, match="BitBlt boom"):
        reader_bb.capture_region_rgb(0, 0, 4, 4)
    assert gdi32_bb.calls[-3:] == [
        ("SelectObject", (23, 45)),
        ("DeleteObject", (34,)),
        ("DeleteDC", (23,)),
    ]
    assert user32_bb.calls[-1] == ("ReleaseDC", (None, 13))

    # Exceção em GetDIBits -> SelectObject restore, DeleteObject, DeleteDC e ReleaseDC chamados
    user32_dib = _FakeUser32(hdc=14)
    gdi32_dib = _FakeGdi32(
        mem_dc=24, bmp=35, old_obj=46, get_dibits_exc=RuntimeError("GetDIBits boom")
    )
    reader_dib = Win32PixelReader(gdi32_dll=gdi32_dib, user32_dll=user32_dib)
    with pytest.raises(RuntimeError, match="GetDIBits boom"):
        reader_dib.capture_region_rgb(0, 0, 4, 4)
    assert gdi32_dib.calls[-3:] == [
        ("SelectObject", (24, 46)),
        ("DeleteObject", (35,)),
        ("DeleteDC", (24,)),
    ]
    assert user32_dib.calls[-1] == ("ReleaseDC", (None, 14))

    # Falha lógica em SelectObject (0 / -1) ainda libera bmp, mem_dc e hdc
    user32_sel = _FakeUser32(hdc=15)
    gdi32_sel = _FakeGdi32(mem_dc=25, bmp=36, old_obj=-1)
    reader_sel = Win32PixelReader(gdi32_dll=gdi32_sel, user32_dll=user32_sel)
    assert reader_sel.capture_region_rgb(0, 0, 2, 2) is None
    assert gdi32_sel.calls[-2:] == [
        ("DeleteObject", (36,)),
        ("DeleteDC", (25,)),
    ]
    assert user32_sel.calls[-1] == ("ReleaseDC", (None, 15))
