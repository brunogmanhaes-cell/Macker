"""Gera o banner Social Preview 1280x640 do Macker usando apenas PySide6 e stdlib."""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32" and Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from generate_assets import _ensure_gui_app, render_icon_image  # noqa: E402

BANNER_WIDTH = 1280
BANNER_HEIGHT = 640
DEFAULT_OUTPUT = ROOT_DIR / "docs" / "assets" / "social-preview.png"
DEFAULT_SCREENSHOT = ROOT_DIR / "docs" / "assets" / "preview-timeline-pt.png"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_version(fallback: str = "3.4.3") -> str:
    init_path = ROOT_DIR / "src" / "macker" / "__init__.py"
    try:
        content = init_path.read_text(encoding="utf-8")
        match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', content, re.MULTILINE)
        if match:
            return match.group(1).strip()
    except OSError:
        pass
    return fallback


def _make_font(size_px: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies(["Segoe UI", "Inter", "Liberation Sans", "DejaVu Sans", "Arial"])
    font.setPixelSize(size_px)
    font.setWeight(weight)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def _draw_pills(
    painter: QPainter,
    labels: list[tuple[str, bool]],
    start_x: float,
    start_y: float,
    max_width: float,
) -> None:
    font = _make_font(14, QFont.Weight.DemiBold)
    painter.setFont(font)
    metrics = QFontMetricsF(font)

    pad_x = 13.0
    pill_h = 30.0
    gap_x = 10.0
    gap_y = 10.0

    x = start_x
    y = start_y

    for text, is_accent in labels:
        text_w = metrics.horizontalAdvance(text)
        pill_w = text_w + pad_x * 2.0
        if x > start_x and (x + pill_w) > (start_x + max_width):
            x = start_x
            y += pill_h + gap_y

        pill_rect = QRectF(x, y, pill_w, pill_h)
        if is_accent:
            painter.setBrush(QColor(59, 130, 246, 38))
            painter.setPen(QPen(QColor(59, 130, 246, 128), 1.2))
            text_color = QColor("#93C5FD")
        else:
            painter.setBrush(QColor(24, 24, 27, 220))
            painter.setPen(QPen(QColor("#27272A"), 1.2))
            text_color = QColor("#D4D4D8")

        painter.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
        painter.setPen(text_color)
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)

        x += pill_w + gap_x


def _draw_window_frame(painter: QPainter, screenshot_path: Path, frame_rect: QRectF) -> None:
    radius = 16.0
    header_h = 34.0

    # Soft outer shadow
    for i, alpha in ((18, 20), (12, 28), (6, 38)):
        shadow_rect = frame_rect.adjusted(-float(i) * 0.4, float(i) * 0.35, float(i) * 0.4, float(i))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, alpha))
        painter.drawRoundedRect(shadow_rect, radius + i * 0.25, radius + i * 0.25)

    # Clip rounded window container
    clip_path = QPainterPath()
    clip_path.addRoundedRect(frame_rect, radius, radius)
    painter.save()
    painter.setClipPath(clip_path)

    # Window background
    painter.fillRect(frame_rect, QColor("#111318"))

    # Top chrome bar
    header_rect = QRectF(frame_rect.left(), frame_rect.top(), frame_rect.width(), header_h)
    header_grad = QLinearGradient(header_rect.topLeft(), header_rect.bottomLeft())
    header_grad.setColorAt(0.0, QColor("#1E2028"))
    header_grad.setColorAt(1.0, QColor("#16181F"))
    painter.fillRect(header_rect, header_grad)

    # Subtle separator line
    painter.setPen(QPen(QColor("#27272A"), 1.0))
    painter.drawLine(
        QPointF(frame_rect.left(), frame_rect.top() + header_h),
        QPointF(frame_rect.right(), frame_rect.top() + header_h),
    )

    # 3 minimal window dots
    dot_y = frame_rect.top() + header_h / 2.0
    dot_specs = (
        (frame_rect.left() + 20.0, QColor("#EF4444")),
        (frame_rect.left() + 36.0, QColor("#52525B")),
        (frame_rect.left() + 52.0, QColor("#3F3F46")),
    )
    painter.setPen(Qt.PenStyle.NoPen)
    for dot_x, dot_color in dot_specs:
        painter.setBrush(dot_color)
        painter.drawEllipse(QPointF(dot_x, dot_y), 4.5, 4.5)

    # Subtle window title label
    title_font = _make_font(12, QFont.Weight.Medium)
    painter.setFont(title_font)
    painter.setPen(QColor("#71717A"))
    painter.drawText(
        QRectF(frame_rect.left() + 72.0, frame_rect.top(), frame_rect.width() - 92.0, header_h),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        "Macker — Timeline",
    )

    # Screenshot area
    content_rect = QRectF(
        frame_rect.left(),
        frame_rect.top() + header_h,
        frame_rect.width(),
        frame_rect.height() - header_h,
    )
    if screenshot_path.is_file():
        shot = QImage(str(screenshot_path))
        if not shot.isNull():
            target_w = int(round(content_rect.width()))
            target_h = int(round(content_rect.height()))
            scaled = shot.scaled(
                target_w,
                target_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            draw_x = content_rect.left() + (content_rect.width() - scaled.width()) / 2.0
            draw_y = content_rect.top() + (content_rect.height() - scaled.height()) / 2.0
            painter.drawImage(QPointF(draw_x, draw_y), scaled)

    painter.restore()

    # Crisp frame border
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor("#27272A"), 1.5))
    painter.drawRoundedRect(frame_rect, radius, radius)

    # Subtle top highlight edge
    highlight_grad = QLinearGradient(frame_rect.topLeft(), frame_rect.topRight())
    highlight_grad.setColorAt(0.0, QColor(255, 255, 255, 10))
    highlight_grad.setColorAt(0.5, QColor(255, 255, 255, 38))
    highlight_grad.setColorAt(1.0, QColor(255, 255, 255, 10))
    painter.setPen(QPen(highlight_grad, 1.0))
    painter.drawLine(
        QPointF(frame_rect.left() + radius, frame_rect.top() + 0.75),
        QPointF(frame_rect.right() - radius, frame_rect.top() + 0.75),
    )


def render_social_preview(
    version: str | None = None,
    screenshot_path: Path = DEFAULT_SCREENSHOT,
) -> QImage:
    """Renderiza o banner RGBA 1280x640 para Social Preview e OpenGraph."""
    _ensure_gui_app()
    ver = version if version else _read_version()

    img = QImage(BANNER_WIDTH, BANNER_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#0B0C0E"))

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # Background dark gradient #0B0C0E -> #14171D
    bg_grad = QLinearGradient(0.0, 0.0, float(BANNER_WIDTH), float(BANNER_HEIGHT))
    bg_grad.setColorAt(0.0, QColor("#0B0C0E"))
    bg_grad.setColorAt(0.55, QColor("#0F1116"))
    bg_grad.setColorAt(1.0, QColor("#14171D"))
    p.fillRect(0, 0, BANNER_WIDTH, BANNER_HEIGHT, bg_grad)

    # Subtle blue radial glow (#3B82F6) behind window mockup
    blue_glow = QRadialGradient(930.0, 310.0, 520.0)
    blue_glow.setColorAt(0.0, QColor(59, 130, 246, 56))
    blue_glow.setColorAt(0.45, QColor(59, 130, 246, 20))
    blue_glow.setColorAt(1.0, QColor(59, 130, 246, 0))
    p.fillRect(0, 0, BANNER_WIDTH, BANNER_HEIGHT, blue_glow)

    # Secondary subtle red accent glow (#EF4444) near logo / bottom-left
    red_glow = QRadialGradient(140.0, 520.0, 360.0)
    red_glow.setColorAt(0.0, QColor(239, 68, 68, 28))
    red_glow.setColorAt(0.5, QColor(239, 68, 68, 8))
    red_glow.setColorAt(1.0, QColor(239, 68, 68, 0))
    p.fillRect(0, 0, BANNER_WIDTH, BANNER_HEIGHT, red_glow)

    # Subtle architectural dot grid
    dot_pen = QPen(QColor(255, 255, 255, 11), 1.5)
    p.setPen(dot_pen)
    for gx in range(32, BANNER_WIDTH, 40):
        for gy in range(32, BANNER_HEIGHT, 40):
            p.drawPoint(gx, gy)

    # Thin top accent line blending #EF4444 and #3B82F6
    top_line = QLinearGradient(0.0, 0.0, float(BANNER_WIDTH), 0.0)
    top_line.setColorAt(0.0, QColor(239, 68, 68, 200))
    top_line.setColorAt(0.32, QColor(59, 130, 246, 200))
    top_line.setColorAt(1.0, QColor(59, 130, 246, 24))
    p.fillRect(QRectF(0.0, 0.0, float(BANNER_WIDTH), 3.0), top_line)

    # Subtle outer frame border
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
    p.drawRect(QRectF(0.5, 0.5, BANNER_WIDTH - 1.0, BANNER_HEIGHT - 1.0))

    # Left column (~44%): x=56, w=472
    left_x = 56.0
    left_w = 472.0

    # Icon rendered at 128px (drawn crisp at 92x92) + Macker wordmark
    icon_img = render_icon_image(128)
    icon_draw_size = 92.0
    brand_y = 114.0
    p.drawImage(
        QRectF(left_x, brand_y, icon_draw_size, icon_draw_size),
        icon_img,
        QRectF(0.0, 0.0, float(icon_img.width()), float(icon_img.height())),
    )

    wordmark_font = _make_font(54, QFont.Weight.Bold)
    p.setFont(wordmark_font)
    p.setPen(QColor("#FAFAFA"))
    p.drawText(
        QRectF(left_x + icon_draw_size + 20.0, brand_y, left_w - icon_draw_size - 20.0, icon_draw_size),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        "Macker",
    )

    # Small red accent bar under brand block
    p.setPen(Qt.PenStyle.NoPen)
    accent_bar = QLinearGradient(left_x, 0.0, left_x + 76.0, 0.0)
    accent_bar.setColorAt(0.0, QColor("#EF4444"))
    accent_bar.setColorAt(1.0, QColor("#3B82F6"))
    p.setBrush(accent_bar)
    p.drawRoundedRect(QRectF(left_x, 232.0, 76.0, 4.0), 2.0, 2.0)

    # Headline
    headline_font = _make_font(33, QFont.Weight.Bold)
    p.setFont(headline_font)
    p.setPen(QColor("#F4F4F5"))
    headline_rect = QRectF(left_x, 254.0, left_w, 96.0)
    p.drawText(
        headline_rect,
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
        "Macro Recorder & Auto Clicker para Windows",
    )

    # Subtitle
    sub_font = _make_font(18, QFont.Weight.Normal)
    p.setFont(sub_font)
    p.setPen(QColor("#A1A1AA"))
    sub_rect = QRectF(left_x, 362.0, left_w, 66.0)
    p.drawText(
        sub_rect,
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
        "Timeline visual · Teclas simultâneas · 10 ms · Foco seguro",
    )

    # Feature & metadata pills
    pills = [
        ("Windows 10/11", False),
        ("GPL-3.0", False),
        ("SHA-256", False),
        (f"v{ver}", True),
    ]
    _draw_pills(p, pills, left_x, 454.0, left_w)

    # Right column (~56%): rounded dark window frame showing preview-timeline-pt.png (16:9)
    frame_w = 668.0
    header_h = 34.0
    content_h = round(frame_w * 9.0 / 16.0)  # 376px for exact 16:9
    frame_h = header_h + content_h
    frame_x = BANNER_WIDTH - 48.0 - frame_w
    frame_y = (BANNER_HEIGHT - frame_h) / 2.0
    _draw_window_frame(p, screenshot_path, QRectF(frame_x, frame_y, frame_w, frame_h))

    p.end()
    return img


def generate_social_preview(
    output_path: Path = DEFAULT_OUTPUT,
    screenshot_path: Path = DEFAULT_SCREENSHOT,
) -> Path:
    img = render_social_preview(screenshot_path=screenshot_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not img.save(str(output_path), "PNG"):
        raise RuntimeError(f"Falha ao salvar Social Preview PNG em: {output_path}")
    return output_path


def check_social_preview(path: Path) -> bool:
    if not path.is_file():
        print(f"ERRO: arquivo ausente: {path}", file=sys.stderr)
        return False
    raw = path.read_bytes()
    if len(raw) < 24 or raw[:8] != PNG_SIGNATURE:
        print(f"ERRO: PNG inválido: {path}", file=sys.stderr)
        return False
    width, height = struct.unpack(">II", raw[16:24])
    if (width, height) != (BANNER_WIDTH, BANNER_HEIGHT):
        print(
            f"ERRO: dimensões esperadas {BANNER_WIDTH}x{BANNER_HEIGHT}, "
            f"encontradas {width}x{height}",
            file=sys.stderr,
        )
        return False
    print(f"OK: {path} ({width}x{height}, {len(raw)} bytes)")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Gera ou valida a imagem Social Preview 1280x640 do Macker."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Caminho de saída do PNG (padrão: docs/assets/social-preview.png).",
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        default=DEFAULT_SCREENSHOT,
        help="Captura de tela usada na moldura direita.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Apenas valida se o PNG existente está íntegro e em 1280x640.",
    )
    args = parser.parse_args()

    if args.check:
        return 0 if check_social_preview(args.output) else 1

    out = generate_social_preview(output_path=args.output, screenshot_path=args.screenshot)
    raw = out.read_bytes()
    width, height = struct.unpack(">II", raw[16:24])
    print(f"Social preview gerado: {out} ({width}x{height}, {len(raw)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
