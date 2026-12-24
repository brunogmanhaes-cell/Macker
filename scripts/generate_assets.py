"""Gera o ícone multi-resolução assets/macker.ico (16 a 256 px) para o executável."""

from __future__ import annotations

import argparse
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen

SIZES = (16, 24, 32, 48, 64, 128, 256)


def render_icon_image(size: int) -> QImage:
    """Desenha o emblema geométrico do Macker otimizado para qualquer escala."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    margin = max(1.0, s * 0.06)
    rect = QRectF(margin, margin, s - 2 * margin, s - 2 * margin)
    radius = s * 0.22

    # Fundo grafite neutro com borda sutil (legível em barras claras e escuras)
    p.setBrush(QColor("#18181B"))
    border_w = max(1.0, s * 0.045)
    p.setPen(QPen(QColor("#3F3F46"), border_w))
    p.drawRoundedRect(rect, radius, radius)

    # Monograma geométrico 'M' nítido
    m_path = QPainterPath()
    left_x = s * 0.25
    right_x = s * 0.75
    top_y = s * 0.28
    bottom_y = s * 0.74
    mid_x = s * 0.50
    mid_y = s * 0.56

    m_path.moveTo(left_x, bottom_y)
    m_path.lineTo(left_x, top_y)
    m_path.lineTo(mid_x, mid_y)
    m_path.lineTo(right_x, top_y)
    m_path.lineTo(right_x, bottom_y)

    stroke_w = max(1.8, s * 0.105)
    pen = QPen(
        QColor("#F4F4F5"),
        stroke_w,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(m_path)

    # Ponto de gravação/pulso sutil no centro-baixo (identidade de Macro Recorder)
    dot_r = max(1.4, s * 0.085)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#EF4444"))
    p.drawEllipse(QPointF(mid_x, s * 0.76), dot_r, dot_r)

    p.end()
    return img


def _image_to_png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    if not buf.open(QIODevice.OpenModeFlag.WriteOnly):
        raise RuntimeError("Falha ao abrir buffer PNG para o ícone.")
    try:
        ok = img.save(buf, "PNG")
        if not ok or buf.size() == 0:
            raise RuntimeError("Falha ao codificar frame PNG do ícone.")
        return bytes(buf.data())
    finally:
        buf.close()


def build_ico(output_path: Path) -> Path:
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])

    frames: list[tuple[int, bytes]] = [
        (sz, _image_to_png_bytes(render_icon_image(sz))) for sz in SIZES
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(frames))
    directory_entries = bytearray()
    payload = bytearray()

    offset = 6 + 16 * len(frames)
    for sz, png_bytes in frames:
        w = 0 if sz >= 256 else sz
        h = 0 if sz >= 256 else sz
        directory_entries += struct.pack(
            "<BBBBHHII",
            w,
            h,
            0,
            0,
            1,
            32,
            len(png_bytes),
            offset,
        )
        payload += png_bytes
        offset += len(png_bytes)

    output_path.write_bytes(header + directory_entries + payload)
    return output_path


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Gera ícone multi-resolução Macker ICO.")
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "assets" / "macker.ico",
        help="Caminho do arquivo .ico de saída.",
    )
    ns = parser.parse_args()
    out = build_ico(ns.output)
    print(f"Ícone gerado: {out} ({out.stat().st_size} bytes)")
