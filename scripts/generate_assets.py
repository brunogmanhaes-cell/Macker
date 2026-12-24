"""Gera os ícones multi-resolução e bitmaps do instalador Inno Setup do Macker."""

from __future__ import annotations

import argparse
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)

SIZES = (16, 24, 32, 48, 64, 128, 256)
SIDEBAR_SIZE = (164, 314)
HEADER_SIZE = (55, 58)


def _ensure_gui_app() -> None:
    if QGuiApplication.instance() is None:
        QGuiApplication([])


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


def render_doc_icon_image(size: int) -> QImage:
    """Desenha o ícone de documento .macker (folha grafite com canto dobrado e acento)."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    left = s * 0.14
    right = s * 0.86
    top = s * 0.08
    bottom = s * 0.92
    fold = s * 0.22
    stroke_w = max(1.0, s * 0.038)

    # Silhueta da folha com canto superior direito dobrado
    page = QPainterPath()
    page.moveTo(left, top)
    page.lineTo(right - fold, top)
    page.lineTo(right, top + fold)
    page.lineTo(right, bottom)
    page.lineTo(left, bottom)
    page.closeSubpath()

    p.setBrush(QColor("#1C1C20"))
    p.setPen(QPen(QColor("#4B4B57"), stroke_w))
    p.drawPath(page)

    # Dobra do canto
    corner = QPainterPath()
    corner.moveTo(right - fold, top)
    corner.lineTo(right - fold, top + fold)
    corner.lineTo(right, top + fold)
    corner.closeSubpath()
    p.setBrush(QColor("#2F2F38"))
    p.setPen(QPen(QColor("#4B4B57"), max(0.8, stroke_w * 0.7)))
    p.drawPath(corner)

    # Faixa lateral de destaque (azul Macker) diferenciando arquivos .macker do .exe
    stripe_w = max(1.8, s * 0.075)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3B82F6"))
    p.drawRect(QRectF(left + stroke_w * 0.4, top + s * 0.10, stripe_w, (bottom - top) - s * 0.20))

    # Monograma 'M' limpo
    m_path = QPainterPath()
    m_left = s * 0.34
    m_right = s * 0.72
    m_top = s * 0.39
    m_bottom = s * 0.71
    m_mid_x = (m_left + m_right) / 2.0
    m_mid_y = s * 0.58

    m_path.moveTo(m_left, m_bottom)
    m_path.lineTo(m_left, m_top)
    m_path.lineTo(m_mid_x, m_mid_y)
    m_path.lineTo(m_right, m_top)
    m_path.lineTo(m_right, m_bottom)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(
        QPen(
            QColor("#F4F4F5"),
            max(1.4, s * 0.072),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.drawPath(m_path)

    # Ponto vermelho sutil abaixo do M
    dot_r = max(1.1, s * 0.055)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#EF4444"))
    p.drawEllipse(QPointF(m_mid_x, s * 0.78), dot_r, dot_r)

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


def _write_ico_from_renderer(output_path: Path, renderer) -> Path:
    _ensure_gui_app()
    frames: list[tuple[int, bytes]] = [
        (sz, _image_to_png_bytes(renderer(sz))) for sz in SIZES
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
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError(f"Falha ao gravar ícone ICO: {output_path}")
    return output_path


def build_ico(output_path: Path) -> Path:
    return _write_ico_from_renderer(output_path, render_icon_image)


def build_doc_ico(output_path: Path) -> Path:
    return _write_ico_from_renderer(output_path, render_doc_icon_image)


def _save_bmp_rgb24(img: QImage, output_path: Path) -> Path:
    rgb = img.convertToFormat(QImage.Format.Format_RGB888)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ok = rgb.save(str(output_path), "BMP")
    if not ok or not output_path.exists() or output_path.stat().st_size <= 54:
        raise RuntimeError(f"Falha ao salvar bitmap BMP 24-bit: {output_path}")
    data = output_path.read_bytes()
    if not data.startswith(b"BM"):
        raise RuntimeError(f"Cabeçalho BMP inválido gerado em: {output_path}")
    return output_path


def render_installer_sidebar() -> QImage:
    """Painel lateral 164x314 (RGB888) para o assistente Inno Setup."""
    w, h = SIDEBAR_SIZE
    img = QImage(w, h, QImage.Format.Format_RGB888)
    img.fill(QColor("#141416"))

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0.0, QColor("#141416"))
    grad.setColorAt(1.0, QColor("#1E1E24"))
    p.fillRect(0, 0, w, h, grad)

    # Faixa de acento vertical sutil na borda direita
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3B82F6"))
    p.drawRect(w - 3, 0, 3, h)

    # Linhas geométricas discretas remetendo a timeline de macro
    timeline_bars = (
        (22, 204, 84, 5, "#25344D"),
        (46, 218, 62, 5, "#3B82F6"),
        (22, 232, 114, 5, "#2A2A33"),
        (60, 246, 76, 5, "#1D4ED8"),
        (22, 260, 48, 5, "#EF4444"),
        (78, 260, 58, 5, "#2A2A33"),
    )
    for bx, by, bw, bh, color in timeline_bars:
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 2.5, 2.5)

    # Emblema principal centralizado no terço superior
    icon_img = render_icon_image(76)
    p.drawImage((w - 76) // 2, 68, icon_img)

    # Borda inferior discreta
    p.setBrush(QColor("#2D2D35"))
    p.drawRect(22, 178, w - 44, 1)

    p.end()
    return img


def render_installer_header() -> QImage:
    """Cabeçalho compacto 55x58 (RGB888) para páginas internas do Inno Setup."""
    w, h = HEADER_SIZE
    img = QImage(w, h, QImage.Format.Format_RGB888)
    img.fill(QColor("#141416"))

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    icon_img = render_icon_image(42)
    p.drawImage((w - 42) // 2, (h - 42) // 2, icon_img)
    p.end()
    return img


def build_installer_bitmaps(assets_dir: Path) -> tuple[Path, Path]:
    _ensure_gui_app()
    sidebar_path = _save_bmp_rgb24(
        render_installer_sidebar(), assets_dir / "installer_sidebar.bmp"
    )
    header_path = _save_bmp_rgb24(
        render_installer_header(), assets_dir / "installer_header.bmp"
    )
    return sidebar_path, header_path


def build_all_assets(assets_dir: Path) -> dict[str, Path]:
    app_ico = build_ico(assets_dir / "macker.ico")
    doc_ico = build_doc_ico(assets_dir / "macker_doc.ico")
    sidebar_bmp, header_bmp = build_installer_bitmaps(assets_dir)
    return {
        "macker.ico": app_ico,
        "macker_doc.ico": doc_ico,
        "installer_sidebar.bmp": sidebar_bmp,
        "installer_header.bmp": header_bmp,
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Gera ícones e bitmaps de instalação do Macker.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Se informado, gera apenas o ícone principal macker.ico neste caminho.",
    )
    ns = parser.parse_args()
    if ns.output is not None:
        out = build_ico(ns.output)
        print(f"Ícone gerado: {out} ({out.stat().st_size} bytes)")
    else:
        generated = build_all_assets(root / "assets")
        for name, path in generated.items():
            print(f"Asset gerado: {name} -> {path} ({path.stat().st_size} bytes)")
