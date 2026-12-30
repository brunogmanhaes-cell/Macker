"""Widget QPainter puro para preview 2D de trajetórias de mouse antes/depois."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from macker.core.i18n import tr
from macker.models.events import MouseEvent
from macker.ui.theme import ThemeName, get_tokens, normalize_theme


class MousePathPreview(QWidget):
    """Renderiza trajetória original (fantasma) vs simplificada com preservação de aspecto."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        theme: ThemeName = "dark",
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._original: list[MouseEvent] = []
        self._simplified: list[MouseEvent] = []
        self.setMinimumHeight(160)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.MinimumExpanding,
        )

    def set_paths(
        self,
        original_events: Sequence[MouseEvent],
        simplified_events: Sequence[MouseEvent],
    ) -> None:
        self._original = list(original_events)
        self._simplified = list(simplified_events)
        self.update()

    def set_theme(self, theme: str) -> None:
        self._theme = normalize_theme(theme)
        self.update()

    def apply_theme(self, theme: str) -> None:
        self.set_theme(theme)

    def retranslate_ui(self) -> None:
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        t = get_tokens(self._theme)
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = QColor(t["bg_input"])
        border = QColor(t["border"])
        muted = QColor(t["text_muted"])
        accent = QColor(t["accent"])
        warning = QColor(t["warning"])

        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(outer, 6.0, 6.0)

        all_events = self._original + self._simplified
        if not all_events:
            painter.setPen(muted)
            font = QFont("Segoe UI", 9)
            painter.setFont(font)
            painter.drawText(
                outer,
                Qt.AlignmentFlag.AlignCenter,
                tr("mouse_path.empty"),
            )
            painter.end()
            return

        pad = 20.0
        header_reserve = 20.0
        plot = outer.adjusted(pad, pad + header_reserve, -pad, -pad)
        if plot.width() <= 4.0 or plot.height() <= 4.0:
            painter.end()
            return

        xs = [float(ev.x) for ev in all_events]
        ys = [float(ev.y) for ev in all_events]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max_x - min_x
        span_y = max_y - min_y

        def _map_point(x: float, y: float) -> QPointF:
            if span_x <= 0.0 and span_y <= 0.0:
                return QPointF(plot.center().x(), plot.center().y())
            if span_x <= 0.0:
                scale = plot.height() / span_y
                px = plot.center().x()
                py = plot.top() + (y - min_y) * scale
                return QPointF(px, py)
            if span_y <= 0.0:
                scale = plot.width() / span_x
                px = plot.left() + (x - min_x) * scale
                py = plot.center().y()
                return QPointF(px, py)
            scale = min(plot.width() / span_x, plot.height() / span_y)
            offset_x = plot.left() + (plot.width() - span_x * scale) * 0.5
            offset_y = plot.top() + (plot.height() - span_y * scale) * 0.5
            return QPointF(
                offset_x + (x - min_x) * scale,
                offset_y + (y - min_y) * scale,
            )

        # Trajetória original (fantasma translúcida)
        if self._original:
            ghost = QColor(muted)
            ghost.setAlpha(90)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ghost, 1.4))
            if len(self._original) >= 2:
                ghost_path = QPainterPath()
                first = _map_point(float(self._original[0].x), float(self._original[0].y))
                ghost_path.moveTo(first)
                for ev in self._original[1:]:
                    ghost_path.lineTo(_map_point(float(ev.x), float(ev.y)))
                painter.drawPath(ghost_path)
            else:
                pt = _map_point(float(self._original[0].x), float(self._original[0].y))
                painter.setBrush(ghost)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(pt, 3.0, 3.0)

        # Trajetória simplificada (destaque accent)
        if self._simplified:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent, 2.0))
            if len(self._simplified) >= 2:
                simp_path = QPainterPath()
                first = _map_point(
                    float(self._simplified[0].x), float(self._simplified[0].y)
                )
                simp_path.moveTo(first)
                for ev in self._simplified[1:]:
                    simp_path.lineTo(_map_point(float(ev.x), float(ev.y)))
                painter.drawPath(simp_path)
            else:
                pt = _map_point(
                    float(self._simplified[0].x), float(self._simplified[0].y)
                )
                painter.setBrush(accent)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(pt, 3.5, 3.5)

        # Marcadores distintos para down / up / wheel
        marker_source = self._simplified if self._simplified else self._original
        for ev in marker_source:
            pt = _map_point(float(ev.x), float(ev.y))
            if ev.event_type == "down":
                painter.setBrush(accent)
                painter.setPen(QPen(bg, 1.0))
                painter.drawEllipse(pt, 4.0, 4.0)
            elif ev.event_type == "up":
                painter.setBrush(bg)
                painter.setPen(QPen(accent, 1.8))
                painter.drawEllipse(pt, 4.2, 4.2)
            elif ev.event_type == "wheel":
                r = 4.5
                diamond = QPolygonF(
                    [
                        QPointF(pt.x(), pt.y() - r),
                        QPointF(pt.x() + r, pt.y()),
                        QPointF(pt.x(), pt.y() + r),
                        QPointF(pt.x() - r, pt.y()),
                    ]
                )
                painter.setBrush(warning)
                painter.setPen(QPen(bg, 0.8))
                painter.drawPolygon(diamond)

        # Métricas compactas no cabeçalho
        orig_count = len(self._original)
        simp_count = len(self._simplified)
        if orig_count > 0:
            pct = max(0.0, (1.0 - (simp_count / orig_count)) * 100.0)
            metrics = tr(
                "mouse_path.metrics",
                original=orig_count,
                simplified=simp_count,
                pct=f"{pct:.0f}",
            )
        else:
            metrics = tr(
                "mouse_path.metrics_simple",
                simplified=simp_count,
            )
        painter.setPen(muted)
        font = QFont("Segoe UI", 8)
        painter.setFont(font)
        caption_rect = QRectF(outer.left() + 10.0, outer.top() + 5.0, outer.width() - 20.0, 18.0)
        painter.drawText(
            caption_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            metrics,
        )

        painter.end()
