"""Design System v2.0: temas Grafite Escuro e Claro, QSS completo e ícones vetoriais."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

ThemeName = Literal["dark", "light"]

DARK_TOKENS: dict[str, str] = {
    "bg_app": "#141416",
    "bg_rail": "#111113",
    "bg_surface": "#1C1C20",
    "bg_elevated": "#232328",
    "bg_input": "#17171B",
    "bg_hover": "#2A2A31",
    "bg_pressed": "#33333C",
    "border": "#2D2D35",
    "border_strong": "#3F3F49",
    "text": "#F4F4F5",
    "text_muted": "#9A9AA4",
    "text_disabled": "#5A5A64",
    "accent": "#3B82F6",
    "accent_hover": "#2563EB",
    "accent_soft": "#1D2C45",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "success": "#16A34A",
    "success_hover": "#15803D",
    "warning": "#D97706",
    "warning_hover": "#B45309",
    "table_alt": "#18181C",
    "table_sel": "#25344D",
    "bar_kb": "#3B82F6",
    "bar_live": "#EF4444",
    "bar_mouse": "#52525B",
    "scrollbar": "#34343D",
    "scrollbar_hover": "#4B4B57",
}

LIGHT_TOKENS: dict[str, str] = {
    "bg_app": "#F4F4F6",
    "bg_rail": "#EBEBEF",
    "bg_surface": "#FFFFFF",
    "bg_elevated": "#F8F8FA",
    "bg_input": "#FFFFFF",
    "bg_hover": "#E6E6EC",
    "bg_pressed": "#D8D8E0",
    "border": "#DCDCE2",
    "border_strong": "#C4C4CE",
    "text": "#18181B",
    "text_muted": "#64646F",
    "text_disabled": "#A1A1AA",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_soft": "#DBEAFE",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "success": "#16A34A",
    "success_hover": "#15803D",
    "warning": "#D97706",
    "warning_hover": "#B45309",
    "table_alt": "#FAFAFC",
    "table_sel": "#DBEAFE",
    "bar_kb": "#2563EB",
    "bar_live": "#DC2626",
    "bar_mouse": "#A1A1AA",
    "scrollbar": "#C8C8D2",
    "scrollbar_hover": "#A6A6B4",
}


_QSS_ICON_CACHE: dict[tuple[str, str], str] = {}


def get_tokens(theme: ThemeName) -> dict[str, str]:
    return LIGHT_TOKENS if theme == "light" else DARK_TOKENS


def _ensure_qss_indicator_icons(theme: ThemeName) -> dict[str, str]:
    """Gera PNGs leves em cache temporário para checkmark e seta de QComboBox (sem QtSvg)."""
    if QGuiApplication.instance() is None:
        return {}

    t = get_tokens(theme)
    cache_dir = Path(tempfile.gettempdir()) / "macker_qss_icons"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return {}

    specs = (
        ("check", "#FFFFFF"),
        ("chevron", t["text_muted"]),
        ("chevron_disabled", t["text_disabled"]),
        ("chevron_up", t["text_muted"]),
        ("chevron_up_disabled", t["text_disabled"]),
    )
    paths: dict[str, str] = {}
    for kind, color in specs:
        key = (kind, color)
        cached = _QSS_ICON_CACHE.get(key)
        if cached and Path(cached).exists():
            paths[kind] = cached
            continue

        slug = color.lstrip("#").lower()
        target = cache_dir / f"macker_{kind}_{slug}.png"
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if kind == "check":
            pen = QPen(
                QColor(color),
                3.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            p.setPen(pen)
            p.drawLine(QPointF(5.5, 12.5), QPointF(10.0, 17.0))
            p.drawLine(QPointF(10.0, 17.0), QPointF(18.5, 7.2))
        elif kind.startswith("chevron_up"):
            pen = QPen(
                QColor(color),
                2.4,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            p.setPen(pen)
            p.drawLine(QPointF(6.5, 15.0), QPointF(12.0, 9.5))
            p.drawLine(QPointF(12.0, 9.5), QPointF(17.5, 15.0))
        else:
            pen = QPen(
                QColor(color),
                2.4,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            p.setPen(pen)
            p.drawLine(QPointF(6.5, 9.5), QPointF(12.0, 15.0))
            p.drawLine(QPointF(12.0, 15.0), QPointF(17.5, 9.5))
        p.end()

        if pm.save(str(target), "PNG"):
            posix = target.as_posix()
            _QSS_ICON_CACHE[key] = posix
            paths[kind] = posix

    return paths


def build_stylesheet(theme: ThemeName = "dark") -> str:
    t = get_tokens(theme)
    icons = _ensure_qss_indicator_icons(theme)
    check_rule = f'image: url("{icons["check"]}");' if "check" in icons else ""
    chevron_rule = (
        f'image: url("{icons["chevron"]}");' if "chevron" in icons else ""
    )
    chevron_disabled_rule = (
        f'image: url("{icons["chevron_disabled"]}");'
        if "chevron_disabled" in icons
        else ""
    )
    chevron_up_rule = (
        f'image: url("{icons["chevron_up"]}");' if "chevron_up" in icons else ""
    )
    chevron_up_disabled_rule = (
        f'image: url("{icons["chevron_up_disabled"]}");'
        if "chevron_up_disabled" in icons
        else ""
    )
    return f"""
QMainWindow, QDialog, QMessageBox {{
    background-color: {t["bg_app"]};
    color: {t["text"]};
}}
QWidget {{
    color: {t["text"]};
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}}
QWidget#centralRoot {{
    background-color: {t["bg_app"]};
}}
QFrame#sidebar {{
    background-color: {t["bg_rail"]};
    border-right: 1px solid {t["border"]};
}}
QFrame#card {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
}}
QFrame#divider {{
    background-color: {t["border"]};
    max-height: 1px;
    min-height: 1px;
}}
QLabel {{
    background-color: transparent;
}}
QLabel#brandTitle {{
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.8px;
    color: {t["text"]};
}}
QLabel#sectionTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {t["text_muted"]};
    letter-spacing: 0.4px;
}}
QLabel#pageHeading {{
    font-size: 17px;
    font-weight: 700;
    color: {t["text"]};
}}
QLabel#mutedLabel {{
    color: {t["text_muted"]};
    font-size: 12px;
}}
QLabel#keyBadge {{
    background-color: {t["bg_input"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 700;
    color: {t["text"]};
}}
QLabel#counterBadge {{
    background-color: {t["bg_elevated"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 700;
    color: {t["text"]};
}}
QLabel#statusPill {{
    background-color: {t["bg_elevated"]};
    border: 1px solid {t["border"]};
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
    color: {t["text_muted"]};
}}
QLabel#statusPill[state="recording"] {{
    background-color: {t["danger"]};
    border-color: {t["danger"]};
    color: #FFFFFF;
}}
QLabel#statusPill[state="playing"], QLabel#statusPill[state="running"] {{
    background-color: {t["success"]};
    border-color: {t["success"]};
    color: #FFFFFF;
}}
QLabel#statusPill[state="paused_focus"] {{
    background-color: {t["warning"]};
    border-color: {t["warning"]};
    color: #FFFFFF;
}}
QLabel#statusPill[state="countdown"] {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    color: #FFFFFF;
}}

/* Botões padrão */
QPushButton {{
    background-color: {t["bg_elevated"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {t["bg_hover"]};
    border-color: {t["border_strong"]};
}}
QPushButton:pressed {{
    background-color: {t["bg_pressed"]};
}}
QPushButton:disabled {{
    background-color: {t["bg_input"]};
    color: {t["text_disabled"]};
    border-color: {t["border"]};
}}
QPushButton#ghostBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    padding: 5px 9px;
}}
QPushButton#ghostBtn:hover {{
    background-color: {t["bg_hover"]};
    border-color: {t["border"]};
}}
QPushButton#ghostBtn:disabled {{
    background-color: transparent;
    border-color: transparent;
    color: {t["text_disabled"]};
}}
QPushButton#iconToolBtn {{
    background-color: transparent;
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 5px 8px;
}}
QPushButton#iconToolBtn:hover {{
    background-color: {t["bg_hover"]};
    border-color: {t["border_strong"]};
}}
QPushButton#iconToolBtn:disabled {{
    background-color: transparent;
    border-color: {t["border"]};
    color: {t["text_disabled"]};
}}

/* Rail de navegação lateral */
QPushButton#navBtn {{
    background-color: transparent;
    color: {t["text_muted"]};
    border: none;
    border-left: 3px solid transparent;
    border-radius: 6px;
    padding: 9px 12px;
    text-align: left;
    font-weight: 600;
}}
QPushButton#navBtn:hover {{
    background-color: {t["bg_hover"]};
    color: {t["text"]};
}}
QPushButton#navBtn[active="true"] {{
    background-color: {t["bg_surface"]};
    color: {t["text"]};
    border-left: 3px solid {t["accent"]};
}}

/* Botão unificado Gravar / Parar */
QPushButton#recordBtn[state="idle"] {{
    background-color: {t["bg_elevated"]};
    border: 1px solid {t["border_strong"]};
    color: {t["text"]};
    padding: 7px 14px;
}}
QPushButton#recordBtn[state="idle"]:hover {{
    background-color: {t["bg_hover"]};
}}
QPushButton#recordBtn[state="recording"], QPushButton#recordBtn[state="countdown"] {{
    background-color: {t["danger"]};
    border: 1px solid {t["danger"]};
    color: #FFFFFF;
    padding: 7px 14px;
}}
QPushButton#recordBtn[state="recording"]:hover, QPushButton#recordBtn[state="countdown"]:hover {{
    background-color: {t["danger_hover"]};
}}

/* Botão unificado Reproduzir / Parar e Auto Clicker Iniciar / Parar */
QPushButton#playBtn[state="idle"], QPushButton#clickerToggleBtn[state="idle"] {{
    background-color: {t["accent"]};
    border: 1px solid {t["accent"]};
    color: #FFFFFF;
    padding: 7px 16px;
}}
QPushButton#playBtn[state="idle"]:hover, QPushButton#clickerToggleBtn[state="idle"]:hover {{
    background-color: {t["accent_hover"]};
}}
QPushButton#playBtn[state="idle"]:disabled, QPushButton#clickerToggleBtn[state="idle"]:disabled {{
    background-color: {t["bg_elevated"]};
    border-color: {t["border"]};
    color: {t["text_disabled"]};
}}
QPushButton#playBtn[state="playing"], QPushButton#clickerToggleBtn[state="running"] {{
    background-color: {t["danger"]};
    border: 1px solid {t["danger"]};
    color: #FFFFFF;
    padding: 7px 16px;
}}
QPushButton#playBtn[state="playing"]:hover, QPushButton#clickerToggleBtn[state="running"]:hover {{
    background-color: {t["danger_hover"]};
}}
QPushButton#playBtn[state="paused_focus"], QPushButton#clickerToggleBtn[state="paused_focus"] {{
    background-color: {t["warning"]};
    border: 1px solid {t["warning"]};
    color: #FFFFFF;
    padding: 7px 16px;
}}
QPushButton#playBtn[state="paused_focus"]:hover, QPushButton#clickerToggleBtn[state="paused_focus"]:hover {{
    background-color: {t["warning_hover"]};
}}

/* Botão toggle infinito */
QPushButton#infinityBtn {{
    background-color: {t["bg_input"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 4px 10px;
    min-width: 36px;
    font-weight: 700;
}}
QPushButton#infinityBtn:hover {{
    border-color: {t["border_strong"]};
    background-color: {t["bg_hover"]};
}}
QPushButton#infinityBtn:checked {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    color: #FFFFFF;
}}

/* Botão de captura de atalho */
QPushButton#hotkeyBtn {{
    background-color: {t["bg_input"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 6px 12px;
    text-align: left;
    min-width: 190px;
}}
QPushButton#hotkeyBtn:hover {{
    border-color: {t["border_strong"]};
}}
QPushButton#hotkeyBtn:checked {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
    color: {t["text"]};
}}

/* Entradas numéricas, texto e combos */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {t["bg_input"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: {t["accent"]};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {t["accent"]};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {t["text_disabled"]};
    background-color: {t["bg_elevated"]};
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background-color: {t["bg_elevated"]};
    border-left: 1px solid {t["border"]};
    width: 18px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {t["bg_hover"]};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    {chevron_up_rule}
    width: 9px;
    height: 9px;
}}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{
    {chevron_up_disabled_rule}
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    {chevron_rule}
    width: 9px;
    height: 9px;
}}
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{
    {chevron_disabled_rule}
}}
QComboBox {{
    padding: 5px 28px 5px 8px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    background: transparent;
    width: 24px;
}}
QComboBox::down-arrow {{
    {chevron_rule}
    width: 12px;
    height: 12px;
}}
QComboBox::down-arrow:disabled {{
    {chevron_disabled_rule}
}}
QComboBox QAbstractItemView {{
    background-color: {t["bg_surface"]};
    color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    selection-background-color: {t["table_sel"]};
    selection-color: {t["text"]};
    outline: none;
    padding: 4px;
}}

/* Checkboxes e Radios */
QCheckBox, QRadioButton {{
    spacing: 8px;
    background-color: transparent;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {t["border_strong"]};
    background-color: {t["bg_input"]};
}}
QCheckBox::indicator:hover {{
    border-color: {t["accent"]};
}}
QCheckBox::indicator:checked {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    {check_rule}
}}
QCheckBox::indicator:disabled {{
    background-color: {t["bg_elevated"]};
    border-color: {t["border"]};
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 8px;
    border: 1px solid {t["border_strong"]};
    background-color: {t["bg_input"]};
}}
QRadioButton::indicator:hover {{
    border-color: {t["accent"]};
}}
QRadioButton::indicator:checked {{
    border: 5px solid {t["accent"]};
    background-color: #FFFFFF;
}}

/* Tabela virtualizada */
QTableView {{
    background-color: {t["bg_input"]};
    alternate-background-color: {t["table_alt"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    gridline-color: {t["border"]};
    selection-background-color: {t["table_sel"]};
    selection-color: {t["text"]};
    outline: none;
}}
QTableView::item {{
    padding: 4px 8px;
    border: none;
}}
QHeaderView::section {{
    background-color: {t["bg_elevated"]};
    color: {t["text_muted"]};
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid {t["border"]};
    border-right: 1px solid {t["border"]};
    font-size: 12px;
    font-weight: 600;
}}

/* Scrollbars slim */
QScrollBar:vertical {{
    background-color: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background-color: {t["scrollbar"]};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {t["scrollbar_hover"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0px;
}}
QScrollBar:horizontal {{
    background-color: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background-color: {t["scrollbar"]};
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {t["scrollbar_hover"]};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0px;
}}

/* Menus, Tooltips e StatusBar */
QMenu {{
    background-color: {t["bg_surface"]};
    color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {t["table_sel"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["border"]};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {t["bg_elevated"]};
    color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 5px;
    padding: 5px 8px;
    font-size: 12px;
}}
QStatusBar {{
    background-color: {t["bg_rail"]};
    border-top: 1px solid {t["border"]};
    color: {t["text_muted"]};
    font-size: 12px;
}}
QStatusBar::item {{
    border: none;
}}

/* ScrollArea transparente para páginas responsivas */
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

/* Rail compacto (só ícones) */
QPushButton#navBtn[compact="true"] {{
    text-align: center;
    padding: 9px 0px;
}}

/* Botões de cabeçalho (Pin e PiP) */
QPushButton#pinBtn, QPushButton#pipBtn, QPushButton#railToggleBtn {{
    background-color: transparent;
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 5px 8px;
}}
QPushButton#pinBtn:hover, QPushButton#pipBtn:hover, QPushButton#railToggleBtn:hover {{
    background-color: {t["bg_hover"]};
    border-color: {t["border_strong"]};
}}
QPushButton#pinBtn:checked {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
    color: {t["text"]};
}}

/* Pulso sutil durante REC */
QLabel#statusPill[state="recording"][pulse="on"] {{
    background-color: #EF4444;
    border-color: #FCA5A5;
    color: #FFFFFF;
}}

/* Slider moderno (opacidade do PiP) */
QSlider::groove:horizontal {{
    height: 4px;
    background-color: {t["border_strong"]};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background-color: {t["accent"]};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background-color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}

/* Modo Mínimo Picture-in-Picture (PiP) */
QFrame#pipFrame {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 10px;
}}
QLabel#pipTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {t["text"]};
}}
QLabel#pipMeta {{
    font-size: 11px;
    color: {t["text_muted"]};
}}
QPushButton#pipSwitchBtn {{
    background-color: transparent;
    color: {t["text_muted"]};
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#pipSwitchBtn:hover {{
    background-color: {t["bg_hover"]};
    color: {t["text"]};
}}
QPushButton#pipSwitchBtn[active="true"] {{
    background-color: {t["bg_elevated"]};
    border-color: {t["border_strong"]};
    color: {t["text"]};
}}
QPushButton#pipIconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px;
}}
QPushButton#pipIconBtn:hover {{
    background-color: {t["bg_hover"]};
    border-color: {t["border"]};
}}
"""


def resolve_asset_path(relative: str) -> Path | None:
    """Resolve caminho de assets tanto em desenvolvimento quanto empacotado via PyInstaller."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / relative)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / relative)
    candidates.append(Path(__file__).resolve().parents[3] / relative)
    candidates.append(Path.cwd() / relative)

    for path in candidates:
        if path.exists():
            return path
    return None


def load_app_icon() -> QIcon:
    """Carrega assets/macker.ico ou gera fallback vetorial idêntico."""
    ico_path = resolve_asset_path("assets/macker.ico")
    if ico_path is not None:
        icon = QIcon(str(ico_path))
        if not icon.isNull():
            return icon

    # Fallback vetorial consistente caso assets/macker.ico não esteja no cwd
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor("#18181B"))
    p.setPen(QPen(QColor("#3F3F46"), 2.5))
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 14, 14)

    path = QPainterPath()
    path.moveTo(16, 47)
    path.lineTo(16, 18)
    path.lineTo(32, 36)
    path.lineTo(48, 18)
    path.lineTo(48, 47)
    p.setPen(
        QPen(
            QColor("#F4F4F5"),
            6.5,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#EF4444"))
    p.drawEllipse(QPointF(32, 49), 5.0, 5.0)
    p.end()
    return QIcon(pixmap)


def make_icon(name: str, color: str, size: int = 16) -> QIcon:
    """Desenha ícones vetoriais monocromáticos limpos via QPainter."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    c = QColor(color)
    pen = QPen(
        c,
        max(1.4, s * 0.11),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "record":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
    elif name == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), 2.0, 2.0)
    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(s * 0.30, s * 0.20)
        tri.lineTo(s * 0.80, s * 0.50)
        tri.lineTo(s * 0.30, s * 0.80)
        tri.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawPath(tri)
    elif name == "macro":
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.24, s * 0.72, s * 0.52), 2.2, 2.2)
        p.drawLine(QPointF(s * 0.28, s * 0.44), QPointF(s * 0.42, s * 0.44))
        p.drawLine(QPointF(s * 0.52, s * 0.44), QPointF(s * 0.72, s * 0.44))
        p.drawLine(QPointF(s * 0.30, s * 0.60), QPointF(s * 0.70, s * 0.60))
    elif name == "clicker":
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.14, s * 0.48, s * 0.72), s * 0.22, s * 0.22)
        p.drawLine(QPointF(s * 0.50, s * 0.16), QPointF(s * 0.50, s * 0.44))
        p.drawLine(QPointF(s * 0.28, s * 0.44), QPointF(s * 0.72, s * 0.44))
    elif name == "settings":
        p.drawEllipse(QRectF(s * 0.32, s * 0.32, s * 0.36, s * 0.36))
        for dx, dy in (
            (0.5, 0.14), (0.5, 0.86), (0.14, 0.5), (0.86, 0.5),
            (0.24, 0.24), (0.76, 0.76), (0.76, 0.24), (0.24, 0.76),
        ):
            p.drawPoint(QPointF(s * dx, s * dy))
    elif name == "infinity":
        p.drawEllipse(QRectF(s * 0.12, s * 0.30, s * 0.38, s * 0.40))
        p.drawEllipse(QRectF(s * 0.50, s * 0.30, s * 0.38, s * 0.40))
    elif name == "plus":
        p.drawLine(QPointF(s * 0.50, s * 0.22), QPointF(s * 0.50, s * 0.78))
        p.drawLine(QPointF(s * 0.22, s * 0.50), QPointF(s * 0.78, s * 0.50))
    elif name == "edit":
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.74, s * 0.26))
        p.drawLine(QPointF(s * 0.62, s * 0.20), QPointF(s * 0.80, s * 0.38))
        p.drawLine(QPointF(s * 0.20, s * 0.80), QPointF(s * 0.38, s * 0.80))
    elif name == "trash":
        p.drawLine(QPointF(s * 0.20, s * 0.28), QPointF(s * 0.80, s * 0.28))
        p.drawLine(QPointF(s * 0.38, s * 0.18), QPointF(s * 0.62, s * 0.18))
        p.drawRoundedRect(QRectF(s * 0.28, s * 0.28, s * 0.44, s * 0.54), 1.5, 1.5)
    elif name == "up":
        p.drawLine(QPointF(s * 0.50, s * 0.78), QPointF(s * 0.50, s * 0.24))
        p.drawLine(QPointF(s * 0.26, s * 0.46), QPointF(s * 0.50, s * 0.22))
        p.drawLine(QPointF(s * 0.74, s * 0.46), QPointF(s * 0.50, s * 0.22))
    elif name == "down":
        p.drawLine(QPointF(s * 0.50, s * 0.22), QPointF(s * 0.50, s * 0.76))
        p.drawLine(QPointF(s * 0.26, s * 0.54), QPointF(s * 0.50, s * 0.78))
        p.drawLine(QPointF(s * 0.74, s * 0.54), QPointF(s * 0.50, s * 0.78))
    elif name == "undo":
        p.drawArc(QRectF(s * 0.22, s * 0.32, s * 0.56, s * 0.44), 0, 180 * 16)
        p.drawLine(QPointF(s * 0.22, s * 0.52), QPointF(s * 0.16, s * 0.34))
        p.drawLine(QPointF(s * 0.22, s * 0.52), QPointF(s * 0.38, s * 0.48))
    elif name == "redo":
        p.drawArc(QRectF(s * 0.22, s * 0.32, s * 0.56, s * 0.44), 0, 180 * 16)
        p.drawLine(QPointF(s * 0.78, s * 0.52), QPointF(s * 0.84, s * 0.34))
        p.drawLine(QPointF(s * 0.78, s * 0.52), QPointF(s * 0.62, s * 0.48))
    elif name == "trim":
        p.drawLine(QPointF(s * 0.22, s * 0.20), QPointF(s * 0.22, s * 0.80))
        p.drawLine(QPointF(s * 0.78, s * 0.50), QPointF(s * 0.34, s * 0.50))
        p.drawLine(QPointF(s * 0.50, s * 0.34), QPointF(s * 0.34, s * 0.50))
        p.drawLine(QPointF(s * 0.50, s * 0.66), QPointF(s * 0.34, s * 0.50))
    elif name == "crosshair" or name == "target":
        p.drawEllipse(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
        p.drawLine(QPointF(s * 0.50, s * 0.10), QPointF(s * 0.50, s * 0.30))
        p.drawLine(QPointF(s * 0.50, s * 0.70), QPointF(s * 0.50, s * 0.90))
        p.drawLine(QPointF(s * 0.10, s * 0.50), QPointF(s * 0.30, s * 0.50))
        p.drawLine(QPointF(s * 0.70, s * 0.50), QPointF(s * 0.90, s * 0.50))
    elif name == "refresh":
        p.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60), 30 * 16, 280 * 16)
        p.drawLine(QPointF(s * 0.74, s * 0.22), QPointF(s * 0.80, s * 0.38))
        p.drawLine(QPointF(s * 0.64, s * 0.36), QPointF(s * 0.80, s * 0.38))
    elif name == "clear":
        p.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.74, s * 0.74))
        p.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.26, s * 0.74))
    elif name == "folder":
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.30, s * 0.72, s * 0.50), 2.0, 2.0)
        p.drawLine(QPointF(s * 0.16, s * 0.30), QPointF(s * 0.44, s * 0.30))
        p.drawLine(QPointF(s * 0.16, s * 0.22), QPointF(s * 0.40, s * 0.22))
    elif name == "save":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 2.0, 2.0)
        p.drawRect(QRectF(s * 0.32, s * 0.18, s * 0.34, s * 0.24))
        p.drawRect(QRectF(s * 0.30, s * 0.54, s * 0.40, s * 0.28))
    elif name == "file_new":
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.14, s * 0.52, s * 0.72), 2.0, 2.0)
        p.drawLine(QPointF(s * 0.50, s * 0.36), QPointF(s * 0.50, s * 0.64))
        p.drawLine(QPointF(s * 0.36, s * 0.50), QPointF(s * 0.64, s * 0.50))
    elif name == "pip":
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.18, s * 0.76, s * 0.64), 2.0, 2.0)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(s * 0.48, s * 0.46, s * 0.32, s * 0.26), 1.2, 1.2)
    elif name == "expand":
        p.drawLine(QPointF(s * 0.18, s * 0.42), QPointF(s * 0.18, s * 0.18))
        p.drawLine(QPointF(s * 0.18, s * 0.18), QPointF(s * 0.42, s * 0.18))
        p.drawLine(QPointF(s * 0.18, s * 0.18), QPointF(s * 0.44, s * 0.44))
        p.drawLine(QPointF(s * 0.82, s * 0.58), QPointF(s * 0.82, s * 0.82))
        p.drawLine(QPointF(s * 0.82, s * 0.82), QPointF(s * 0.58, s * 0.82))
        p.drawLine(QPointF(s * 0.82, s * 0.82), QPointF(s * 0.56, s * 0.56))
    elif name == "pin":
        p.drawLine(QPointF(s * 0.32, s * 0.22), QPointF(s * 0.68, s * 0.22))
        p.drawLine(QPointF(s * 0.38, s * 0.22), QPointF(s * 0.34, s * 0.52))
        p.drawLine(QPointF(s * 0.62, s * 0.22), QPointF(s * 0.66, s * 0.52))
        p.drawLine(QPointF(s * 0.24, s * 0.52), QPointF(s * 0.76, s * 0.52))
        p.drawLine(QPointF(s * 0.50, s * 0.52), QPointF(s * 0.50, s * 0.84))
    elif name == "sidebar":
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.64), 2.0, 2.0)
        p.drawLine(QPointF(s * 0.38, s * 0.20), QPointF(s * 0.38, s * 0.80))
    elif name == "search":
        p.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.46, s * 0.46))
        p.drawLine(QPointF(s * 0.58, s * 0.58), QPointF(s * 0.82, s * 0.82))
    elif name == "shift_time":
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
        p.drawLine(QPointF(s * 0.50, s * 0.30), QPointF(s * 0.50, s * 0.52))
        p.drawLine(QPointF(s * 0.50, s * 0.52), QPointF(s * 0.68, s * 0.60))
    elif name == "library":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 2.0, 2.0)
        p.drawLine(QPointF(s * 0.34, s * 0.36), QPointF(s * 0.66, s * 0.36))
        p.drawLine(QPointF(s * 0.34, s * 0.52), QPointF(s * 0.66, s * 0.52))
        p.drawLine(QPointF(s * 0.34, s * 0.68), QPointF(s * 0.56, s * 0.68))
    elif name == "chevron_up":
        p.drawLine(QPointF(s * 0.24, s * 0.62), QPointF(s * 0.50, s * 0.36))
        p.drawLine(QPointF(s * 0.50, s * 0.36), QPointF(s * 0.76, s * 0.62))
    elif name == "chevron_down":
        p.drawLine(QPointF(s * 0.24, s * 0.38), QPointF(s * 0.50, s * 0.64))
        p.drawLine(QPointF(s * 0.50, s * 0.64), QPointF(s * 0.76, s * 0.38))
    elif name == "folder_open":
        p.drawLine(QPointF(s * 0.14, s * 0.30), QPointF(s * 0.14, s * 0.76))
        p.drawLine(QPointF(s * 0.14, s * 0.30), QPointF(s * 0.42, s * 0.30))
        p.drawLine(QPointF(s * 0.42, s * 0.30), QPointF(s * 0.50, s * 0.38))
        p.drawLine(QPointF(s * 0.50, s * 0.38), QPointF(s * 0.78, s * 0.38))
        p.drawLine(QPointF(s * 0.78, s * 0.38), QPointF(s * 0.78, s * 0.48))
        p.drawLine(QPointF(s * 0.14, s * 0.76), QPointF(s * 0.28, s * 0.50))
        p.drawLine(QPointF(s * 0.28, s * 0.50), QPointF(s * 0.88, s * 0.50))
        p.drawLine(QPointF(s * 0.88, s * 0.50), QPointF(s * 0.74, s * 0.76))
        p.drawLine(QPointF(s * 0.14, s * 0.76), QPointF(s * 0.74, s * 0.76))

    p.end()
    return QIcon(pm)
