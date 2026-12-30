"""Leitura passiva de pixels e regiões da tela via Win32 GDI puro (sem dependências extras).

Limitação conhecida: janelas protegidas por DRM (ex.: streaming com HDCP) e jogos em modo
*exclusive fullscreen* podem retornar pixels pretos (0, 0, 0) ou ``None`` (``CLR_INVALID`` /
falha de ``BitBlt``). O leitor nunca lança erro fatal nesses cenários.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any, Protocol, runtime_checkable

CLR_INVALID = 0xFFFFFFFF
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
BI_RGB = 0

_HGDI_ERROR_VALUES = frozenset({0, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF})


class BITMAPINFOHEADER(ctypes.Structure):
    """Cabeçalho BITMAPINFOHEADER para captura DIB top-down de 32 bits via GetDIBits."""

    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class RGBQUAD(ctypes.Structure):
    """Entrada de paleta RGBQUAD exigida pela struct BITMAPINFO."""

    _fields_ = [
        ("rgbBlue", wintypes.BYTE),
        ("rgbGreen", wintypes.BYTE),
        ("rgbRed", wintypes.BYTE),
        ("rgbReserved", wintypes.BYTE),
    ]


class BITMAPINFO(ctypes.Structure):
    """Struct BITMAPINFO passada a GetDIBits."""

    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", RGBQUAD * 1),
    ]


gdi32: ctypes.WinDLL | None = None
_default_user32: ctypes.WinDLL | None = None

if sys.platform == "win32":
    from .win32_types import user32 as _win32_user32

    _default_user32 = _win32_user32
    _default_user32.GetDC.argtypes = [wintypes.HWND]
    _default_user32.GetDC.restype = wintypes.HDC
    _default_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _default_user32.ReleaseDC.restype = ctypes.c_int

    try:
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi32.GetPixel.restype = wintypes.DWORD
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.BitBlt.argtypes = [
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.DWORD,
        ]
        gdi32.BitBlt.restype = wintypes.BOOL
        gdi32.GetDIBits.argtypes = [
            wintypes.HDC,
            wintypes.HBITMAP,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
            ctypes.POINTER(BITMAPINFO),
            wintypes.UINT,
        ]
        gdi32.GetDIBits.restype = ctypes.c_int
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        gdi32.DeleteDC.restype = wintypes.BOOL
    except OSError:
        gdi32 = None


@runtime_checkable
class PixelBackend(Protocol):
    """Protocolo de leitura de pixels/regiões para desacoplar Core e testes."""

    def get_pixel_rgb(self, x: int, y: int) -> tuple[int, int, int] | None: ...

    def capture_region_rgb(
        self, x: int, y: int, width: int, height: int
    ) -> bytes | None: ...


class Win32PixelReader:
    """Leitor de pixels/regiões baseado em Win32 GDI com liberação garantida de handles.

    Nota sobre limitações do Windows: conteúdo protegido por DRM (HDCP) e jogos em
    *exclusive fullscreen* podem produzir pixels pretos ou ``None`` sem lançar erro.
    """

    def __init__(
        self,
        *,
        gdi32_dll: Any | None = None,
        user32_dll: Any | None = None,
    ) -> None:
        self._gdi32: Any | None = gdi32_dll if gdi32_dll is not None else gdi32
        self._user32: Any | None = user32_dll if user32_dll is not None else _default_user32

    def get_pixel_rgb(self, x: int, y: int) -> tuple[int, int, int] | None:
        """Lê a cor RGB (0..255) no ponto físico ``(x, y)`` do desktop virtual.

        Retorna ``None`` em plataformas não-Windows, coordenadas inválidas ou falha GDI.
        Garante ``ReleaseDC(None, hdc)`` em bloco ``finally``.
        """
        if self._gdi32 is None or self._user32 is None:
            return None

        hdc = self._user32.GetDC(None)
        if not hdc:
            return None
        try:
            color = int(self._gdi32.GetPixel(hdc, int(x), int(y)))
            if (color & 0xFFFFFFFF) == CLR_INVALID:
                return None
            r = color & 0xFF
            g = (color >> 8) & 0xFF
            b = (color >> 16) & 0xFF
            return (r, g, b)
        finally:
            self._user32.ReleaseDC(None, hdc)

    def capture_region_rgb(
        self, x: int, y: int, width: int, height: int
    ) -> bytes | None:
        """Captura região retangular em bytes RGB compactados (row-major, 3 bytes/pixel).

        Retorna ``None`` para dimensões inválidas, plataformas não-Windows ou falha GDI.
        Garante restauração de ``SelectObject`` e liberação de bitmap/DCs em ``finally``.
        """
        w = int(width)
        h = int(height)
        if w <= 0 or h <= 0:
            return None
        if self._gdi32 is None or self._user32 is None:
            return None

        hdc = self._user32.GetDC(None)
        if not hdc:
            return None
        try:
            mem_dc = self._gdi32.CreateCompatibleDC(hdc)
            if not mem_dc:
                return None
            try:
                bmp = self._gdi32.CreateCompatibleBitmap(hdc, w, h)
                if not bmp:
                    return None
                try:
                    old_obj = self._gdi32.SelectObject(mem_dc, bmp)
                    if not old_obj or (
                        isinstance(old_obj, int) and old_obj in _HGDI_ERROR_VALUES
                    ):
                        return None
                    try:
                        ok = self._gdi32.BitBlt(
                            mem_dc,
                            0,
                            0,
                            w,
                            h,
                            hdc,
                            int(x),
                            int(y),
                            SRCCOPY | CAPTUREBLT,
                        )
                        if not ok:
                            return None

                        bmi = BITMAPINFO()
                        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                        bmi.bmiHeader.biWidth = w
                        bmi.bmiHeader.biHeight = -h  # top-down DIB
                        bmi.bmiHeader.biPlanes = 1
                        bmi.bmiHeader.biBitCount = 32
                        bmi.bmiHeader.biCompression = BI_RGB

                        buf = ctypes.create_string_buffer(w * h * 4)
                        lines = int(
                            self._gdi32.GetDIBits(
                                mem_dc,
                                bmp,
                                0,
                                h,
                                buf,
                                ctypes.byref(bmi),
                                DIB_RGB_COLORS,
                            )
                        )
                        if lines <= 0:
                            return None

                        raw = buf.raw
                        out = bytearray(w * h * 3)
                        out[0::3] = raw[2::4]
                        out[1::3] = raw[1::4]
                        out[2::3] = raw[0::4]
                        return bytes(out)
                    finally:
                        self._gdi32.SelectObject(mem_dc, old_obj)
                finally:
                    self._gdi32.DeleteObject(bmp)
            finally:
                self._gdi32.DeleteDC(mem_dc)
        finally:
            self._user32.ReleaseDC(None, hdc)
