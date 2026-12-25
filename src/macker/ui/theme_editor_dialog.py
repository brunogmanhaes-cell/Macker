"""Diálogo modal para criar, editar, validar (WCAG 2.1), importar e exportar temas customizados."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from macker.core.i18n import tr
from macker.models.custom_theme import (
    BUILTIN_THEME_IDS,
    MAX_CUSTOM_THEME_NAME_LEN,
    WCAG_AA_NORMAL_TEXT,
    CustomThemeSpec,
    check_theme_contrast,
    contrast_ratio,
    derive_secondary_tokens,
    export_theme_json,
    import_theme_json,
    infer_is_dark,
    is_valid_custom_theme_id,
    pick_accessible_accent_fg,
    slugify_custom_theme_id,
    validate_hex_color,
)
from macker.native.win32_window import apply_titlebar_theme
from macker.ui.theme import THEMES

EDITABLE_TOKEN_KEYS: tuple[tuple[str, str], ...] = (
    ("bg_app", "Fundo geral"),
    ("bg_surface", "Superfície / cards"),
    ("bg_rail", "Barra lateral"),
    ("bg_elevated", "Elevado"),
    ("bg_input", "Campos de entrada"),
    ("border", "Borda"),
    ("text", "Texto principal"),
    ("text_muted", "Texto secundário"),
    ("accent", "Destaque (accent)"),
    ("bar_kb", "Timeline: teclado"),
    ("bar_live", "Timeline: ao vivo"),
    ("bar_mouse", "Timeline: mouse"),
    ("danger", "Perigo / erro"),
    ("success", "Sucesso"),
    ("warning", "Aviso"),
)


def _t(key: str, default: str, **kwargs: object) -> str:
    """Usa ``tr(key)`` quando disponível em i18n.py, com fallback seguro em PT-BR."""
    template = tr(key)
    if template == key:
        template = default
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return template


def _clone_theme_list(themes: list[CustomThemeSpec]) -> list[CustomThemeSpec]:
    return [
        CustomThemeSpec(
            id=spec.id,
            name=spec.name,
            is_dark=spec.is_dark,
            tokens=dict(spec.tokens),
        )
        for spec in themes
    ]


class ThemeEditorDialog(QDialog):
    """Editor visual de temas personalizados com validação WCAG 2.1 e preview ao vivo."""

    def __init__(
        self,
        custom_themes: list[CustomThemeSpec],
        *,
        active_theme_id: str = "dark",
        preview_callback: Callable[[CustomThemeSpec | None], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._preview_callback = preview_callback
        self._initial_themes: list[CustomThemeSpec] = _clone_theme_list(custom_themes)
        self._initial_active_id: str = active_theme_id
        self._themes: list[CustomThemeSpec] = _clone_theme_list(custom_themes)
        self._deleted_ids: list[str] = []
        self._editing_id: str | None = None
        self._selected_theme_id: str = active_theme_id
        self._draft_base_tokens: dict[str, str] = dict(THEMES["dark"].tokens)
        self._draft_overrides: dict[str, str] = {}
        self._draft_tokens: dict[str, str] = dict(THEMES["dark"].tokens)
        self._draft_dirty: bool = False
        self._preview_reverted: bool = False
        self._color_buttons: dict[str, QPushButton] = {}
        self._color_hex_labels: dict[str, QLabel] = {}
        self._updating_ui: bool = False

        self.result_themes: list[CustomThemeSpec] = _clone_theme_list(self._initial_themes)
        self.selected_theme_id: str = self._initial_active_id
        self.deleted_ids: list[str] = []

        self.setWindowTitle(_t("theme_editor.title", "Editor de Temas Personalizados"))
        self.setModal(True)
        self.setMinimumSize(680, 560)
        self.resize(760, 620)

        self._build_ui()
        self._populate_saved_combo(select_id=active_theme_id)
        self._populate_base_combo()

        initial_custom = self._find_theme(active_theme_id)
        self._initial_draft_pending: bool = (not self._themes and initial_custom is None)
        if initial_custom is not None:
            self._load_custom_theme_into_draft(initial_custom)
        else:
            base_id = active_theme_id if active_theme_id in THEMES else "dark"
            self._start_new_draft_from_base(base_id)

        self._apply_titlebar_safe(infer_is_dark(self._draft_tokens["bg_app"]))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Top selection & clone controls
        top_form = QFormLayout()
        top_form.setSpacing(8)

        saved_row = QHBoxLayout()
        saved_row.setSpacing(8)
        self._saved_combo = QComboBox()
        self._saved_combo.currentIndexChanged.connect(self._on_saved_combo_changed)
        saved_row.addWidget(self._saved_combo, 1)

        self._delete_btn = QPushButton(_t("theme_editor.delete_btn", "Excluir"))
        self._delete_btn.clicked.connect(self._on_delete_clicked)
        saved_row.addWidget(self._delete_btn)
        top_form.addRow(_t("theme_editor.saved_themes", "Tema customizado:"), saved_row)

        base_row = QHBoxLayout()
        base_row.setSpacing(8)
        self._base_combo = QComboBox()
        base_row.addWidget(self._base_combo, 1)

        self._clone_btn = QPushButton(_t("theme_editor.clone_btn", "Novo / Clonar"))
        self._clone_btn.clicked.connect(self._on_clone_clicked)
        base_row.addWidget(self._clone_btn)
        top_form.addRow(_t("theme_editor.base_theme", "Clonar base:"), base_row)

        self._name_edit = QLineEdit()
        self._name_edit.setMaxLength(MAX_CUSTOM_THEME_NAME_LEN)
        self._name_edit.setPlaceholderText(
            _t("theme_editor.name_placeholder", "Ex.: Meu Tema Escuro")
        )
        self._name_edit.textEdited.connect(self._on_name_edited)
        top_form.addRow(_t("theme_editor.name_label", "Nome:"), self._name_edit)

        root.addLayout(top_form)

        # Center split: token pickers + live preview card
        center = QHBoxLayout()
        center.setSpacing(12)

        colors_group = QGroupBox(_t("theme_editor.colors_group", "Cores principais"))
        colors_outer = QVBoxLayout(colors_group)
        colors_outer.setContentsMargins(8, 8, 8, 8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        colors_container = QWidget()
        grid = QGridLayout(colors_container)
        grid.setContentsMargins(2, 2, 6, 2)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        for row_idx, (token_key, fallback_label) in enumerate(EDITABLE_TOKEN_KEYS):
            lbl = QLabel(_t(f"theme_editor.token.{token_key}", fallback_label))
            hex_lbl = QLabel("#000000")
            hex_lbl.setMinimumWidth(68)
            btn = QPushButton()
            btn.setFixedSize(44, 24)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, key=token_key: self._on_pick_color(key)
            )
            grid.addWidget(lbl, row_idx, 0)
            grid.addWidget(hex_lbl, row_idx, 1)
            grid.addWidget(btn, row_idx, 2)
            self._color_buttons[token_key] = btn
            self._color_hex_labels[token_key] = hex_lbl

        grid.setRowStretch(len(EDITABLE_TOKEN_KEYS), 1)
        scroll.setWidget(colors_container)
        colors_outer.addWidget(scroll, 1)
        center.addWidget(colors_group, 3)

        # Right side: preview card + WCAG info
        preview_group = QGroupBox(_t("theme_editor.preview_group", "Pré-visualização ao vivo"))
        preview_outer = QVBoxLayout(preview_group)
        preview_outer.setContentsMargins(10, 10, 10, 10)
        preview_outer.setSpacing(8)

        self._preview_card = QFrame()
        self._preview_card.setObjectName("ThemePreviewCard")
        card_layout = QVBoxLayout(self._preview_card)
        card_layout.setContentsMargins(12, 12, 12, 12)
        card_layout.setSpacing(8)

        self._preview_surface = QFrame()
        self._preview_surface.setObjectName("ThemePreviewSurface")
        surf_layout = QVBoxLayout(self._preview_surface)
        surf_layout.setContentsMargins(12, 10, 12, 10)
        surf_layout.setSpacing(6)

        self._preview_title = QLabel(
            _t("theme_editor.preview_sample_title", "Prévia do Tema")
        )
        self._preview_body = QLabel(
            _t(
                "theme_editor.preview_sample_body",
                "Texto secundário e controles do editor.",
            )
        )
        self._preview_body.setWordWrap(True)

        self._preview_input = QLineEdit("F8 • 10 ms")
        self._preview_input.setReadOnly(True)

        self._preview_accent_btn = QPushButton(
            _t("theme_editor.preview_sample_btn", "Ação Principal")
        )
        self._preview_accent_btn.setEnabled(False)

        bars_row = QHBoxLayout()
        bars_row.setSpacing(6)
        self._preview_bar_kb = QFrame()
        self._preview_bar_kb.setFixedHeight(10)
        self._preview_bar_live = QFrame()
        self._preview_bar_live.setFixedHeight(10)
        self._preview_bar_mouse = QFrame()
        self._preview_bar_mouse.setFixedHeight(10)
        bars_row.addWidget(self._preview_bar_kb, 3)
        bars_row.addWidget(self._preview_bar_live, 2)
        bars_row.addWidget(self._preview_bar_mouse, 1)

        badges_row = QHBoxLayout()
        badges_row.setSpacing(6)
        self._preview_badge_danger = QLabel(
            _t("theme_editor.preview_status_danger", "Erro")
        )
        self._preview_badge_danger.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_badge_success = QLabel(
            _t("theme_editor.preview_status_success", "OK")
        )
        self._preview_badge_success.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_badge_warning = QLabel(
            _t("theme_editor.preview_status_warning", "Aviso")
        )
        self._preview_badge_warning.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badges_row.addWidget(self._preview_badge_danger, 1)
        badges_row.addWidget(self._preview_badge_success, 1)
        badges_row.addWidget(self._preview_badge_warning, 1)

        surf_layout.addWidget(self._preview_title)
        surf_layout.addWidget(self._preview_body)
        surf_layout.addWidget(self._preview_input)
        surf_layout.addWidget(self._preview_accent_btn)
        surf_layout.addLayout(bars_row)
        surf_layout.addLayout(badges_row)
        card_layout.addWidget(self._preview_surface)
        preview_outer.addWidget(self._preview_card, 1)

        self._meta_label = QLabel()
        self._meta_label.setWordWrap(True)
        preview_outer.addWidget(self._meta_label)

        self._contrast_label = QLabel()
        self._contrast_label.setWordWrap(True)
        preview_outer.addWidget(self._contrast_label)

        center.addWidget(preview_group, 2)
        root.addLayout(center, 1)

        # Status feedback
        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

        # Bottom action buttons
        actions = QHBoxLayout()
        actions.setSpacing(8)

        self._import_btn = QPushButton(_t("theme_editor.import_btn", "Importar JSON"))
        self._import_btn.clicked.connect(self._on_import_clicked)
        self._export_btn = QPushButton(_t("theme_editor.export_btn", "Exportar JSON"))
        self._export_btn.clicked.connect(self._on_export_clicked)
        actions.addWidget(self._import_btn)
        actions.addWidget(self._export_btn)
        actions.addStretch(1)

        self._save_btn = QPushButton(_t("theme_editor.save_btn", "Salvar Tema"))
        self._save_btn.clicked.connect(self._on_save_clicked)
        self._cancel_btn = QPushButton(_t("theme_editor.cancel_btn", "Cancelar"))
        self._cancel_btn.clicked.connect(self.reject)
        self._apply_btn = QPushButton(_t("theme_editor.apply_btn", "Aplicar"))
        self._apply_btn.setDefault(True)
        self._apply_btn.clicked.connect(self._on_apply_clicked)

        actions.addWidget(self._save_btn)
        actions.addWidget(self._cancel_btn)
        actions.addWidget(self._apply_btn)
        root.addLayout(actions)

    def _find_theme(self, theme_id: str) -> CustomThemeSpec | None:
        for spec in self._themes:
            if spec.id == theme_id:
                return spec
        return None

    def _existing_ids(self) -> set[str]:
        return {spec.id for spec in self._themes}

    def _populate_saved_combo(self, *, select_id: str | None = None) -> None:
        self._updating_ui = True
        try:
            self._saved_combo.clear()
            if not self._themes:
                self._saved_combo.addItem(
                    _t("theme_editor.no_saved_themes", "(Nenhum tema customizado)"), ""
                )
                self._saved_combo.setEnabled(False)
                self._delete_btn.setEnabled(False)
            else:
                self._saved_combo.setEnabled(True)
                target_idx = -1
                for idx, spec in enumerate(self._themes):
                    self._saved_combo.addItem(spec.name, spec.id)
                    if spec.id == select_id:
                        target_idx = idx
                self._saved_combo.setCurrentIndex(target_idx)
                self._delete_btn.setEnabled(self._editing_id is not None)
        finally:
            self._updating_ui = False

    def _populate_base_combo(self) -> None:
        current_data = self._base_combo.currentData()
        self._base_combo.blockSignals(True)
        try:
            self._base_combo.clear()
            for theme_id, spec in THEMES.items():
                self._base_combo.addItem(spec.label, theme_id)
            for custom in self._themes:
                self._base_combo.addItem(f"{custom.name} (Custom)", custom.id)
            if current_data:
                idx = self._base_combo.findData(current_data)
                if idx >= 0:
                    self._base_combo.setCurrentIndex(idx)
        finally:
            self._base_combo.blockSignals(False)

    def _resolve_base_tokens(self, base_id: str) -> dict[str, str]:
        if base_id in THEMES:
            return dict(THEMES[base_id].tokens)
        custom = self._find_theme(base_id)
        if custom is not None:
            return dict(custom.tokens)
        return dict(THEMES["dark"].tokens)

    def _start_new_draft_from_base(
        self, base_id: str, *, emit_callback: bool = False
    ) -> None:
        self._editing_id = None
        self._draft_base_tokens = self._resolve_base_tokens(base_id)
        self._draft_overrides = {}
        self._draft_tokens = dict(self._draft_base_tokens)
        self._draft_dirty = False
        if base_id in THEMES:
            base_label = THEMES[base_id].label
        else:
            existing_base = self._find_theme(base_id)
            base_label = existing_base.name if existing_base is not None else "Dark"
        default_name = f"{base_label} Copy"[:MAX_CUSTOM_THEME_NAME_LEN]
        self._updating_ui = True
        try:
            self._name_edit.setText(default_name)
            self._delete_btn.setEnabled(False)
            idx = self._base_combo.findData(base_id)
            if idx >= 0:
                self._base_combo.setCurrentIndex(idx)
        finally:
            self._updating_ui = False
        self._refresh_color_buttons()
        self._refresh_preview(emit_callback=emit_callback)

    def _load_custom_theme_into_draft(self, spec: CustomThemeSpec) -> None:
        self._initial_draft_pending = False
        self._editing_id = spec.id
        self._selected_theme_id = spec.id
        self._draft_base_tokens = dict(spec.tokens)
        self._draft_overrides = {}
        self._draft_tokens = dict(spec.tokens)
        self._draft_dirty = False
        self._updating_ui = True
        try:
            self._name_edit.setText(spec.name)
            self._delete_btn.setEnabled(True)
        finally:
            self._updating_ui = False
        self._refresh_color_buttons()
        self._refresh_preview(emit_callback=True)

    def _refresh_color_buttons(self) -> None:
        for token_key, _label in EDITABLE_TOKEN_KEYS:
            hex_val = self._draft_tokens[token_key]
            btn = self._color_buttons[token_key]
            lbl = self._color_hex_labels[token_key]
            lbl.setText(hex_val)
            btn.setStyleSheet(
                f"background-color: {hex_val}; border: 1px solid #666666; border-radius: 4px;"
            )

    def _build_draft_spec(self, *, theme_id: str | None = None) -> CustomThemeSpec:
        raw_name = self._name_edit.text().strip()
        if not raw_name:
            raw_name = _t("theme_editor.default_new_name", "Meu Tema")
        if theme_id is not None and is_valid_custom_theme_id(theme_id):
            resolved_id = theme_id
        elif self._editing_id is not None and is_valid_custom_theme_id(self._editing_id):
            resolved_id = self._editing_id
        else:
            resolved_id = slugify_custom_theme_id(raw_name, self._existing_ids())
        tokens = dict(self._draft_tokens)
        tokens["accent_fg"] = pick_accessible_accent_fg(tokens["accent"])
        return CustomThemeSpec(
            id=resolved_id,
            name=raw_name,
            is_dark=infer_is_dark(tokens["bg_app"]),
            tokens=tokens,
        )

    def _refresh_preview(self, *, emit_callback: bool = True) -> None:
        tok = self._draft_tokens
        tok["accent_fg"] = pick_accessible_accent_fg(tok["accent"])
        dark = infer_is_dark(tok["bg_app"])

        self._preview_card.setStyleSheet(
            f"#ThemePreviewCard {{ background-color: {tok['bg_app']}; "
            f"border: 1px solid {tok['border']}; border-radius: 8px; }}"
        )
        self._preview_surface.setStyleSheet(
            f"#ThemePreviewSurface {{ background-color: {tok['bg_surface']}; "
            f"border: 1px solid {tok['border']}; border-radius: 6px; }}"
        )
        self._preview_title.setStyleSheet(
            f"color: {tok['text']}; font-weight: bold; font-size: 13px; border: none;"
        )
        self._preview_body.setStyleSheet(
            f"color: {tok['text_muted']}; font-size: 11px; border: none;"
        )
        self._preview_input.setStyleSheet(
            f"background-color: {tok['bg_input']}; color: {tok['text']}; "
            f"border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px;"
        )
        self._preview_accent_btn.setStyleSheet(
            f"background-color: {tok['accent']}; color: {tok['accent_fg']}; "
            f"border: none; border-radius: 4px; padding: 6px 10px; font-weight: bold;"
        )
        self._preview_bar_kb.setStyleSheet(
            f"background-color: {tok['bar_kb']}; border-radius: 3px;"
        )
        self._preview_bar_live.setStyleSheet(
            f"background-color: {tok['bar_live']}; border-radius: 3px;"
        )
        self._preview_bar_mouse.setStyleSheet(
            f"background-color: {tok['bar_mouse']}; border-radius: 3px;"
        )
        for widget, color_key in (
            (self._preview_badge_danger, "danger"),
            (self._preview_badge_success, "success"),
            (self._preview_badge_warning, "warning"),
        ):
            fg = pick_accessible_accent_fg(tok[color_key])
            widget.setStyleSheet(
                f"background-color: {tok[color_key]}; color: {fg}; "
                f"border-radius: 3px; padding: 2px 4px; font-size: 10px; font-weight: bold;"
            )

        mode_label = (
            _t("theme_editor.mode_dark", "Escuro")
            if dark
            else _t("theme_editor.mode_light", "Claro")
        )
        self._meta_label.setText(
            _t(
                "theme_editor.meta_info",
                "Modo: {mode} | Texto do destaque: {accent_fg}",
                mode=mode_label,
                accent_fg=tok["accent_fg"],
            )
        )

        ratio_text = contrast_ratio(tok["text"], tok["bg_surface"])
        ratio_app = contrast_ratio(tok["text"], tok["bg_app"])
        ratio_accent = contrast_ratio(tok["accent_fg"], tok["accent"])
        warnings = check_theme_contrast(tok)
        if not warnings and min(ratio_text, ratio_app, ratio_accent) >= WCAG_AA_NORMAL_TEXT:
            self._contrast_label.setText(
                _t(
                    "theme_editor.contrast_ok",
                    "WCAG 2.1 AA OK — Texto: {text:.1f}:1 | App: {app:.1f}:1 | Destaque: {accent:.1f}:1",
                    text=ratio_text,
                    app=ratio_app,
                    accent=ratio_accent,
                )
            )
            self._contrast_label.setStyleSheet("color: #16A34A; font-weight: 600;")
        else:
            self._contrast_label.setText(
                _t(
                    "theme_editor.contrast_warn",
                    "Aviso WCAG (< 4.5:1) — Texto: {text:.1f}:1 | App: {app:.1f}:1 | Destaque: {accent:.1f}:1",
                    text=ratio_text,
                    app=ratio_app,
                    accent=ratio_accent,
                )
            )
            self._contrast_label.setStyleSheet("color: #D97706; font-weight: 600;")

        self._apply_titlebar_safe(dark)

        if emit_callback and self._preview_callback is not None:
            try:
                self._preview_callback(self._build_draft_spec())
            except ValueError:
                pass

    def _apply_titlebar_safe(self, dark: bool) -> None:
        try:
            apply_titlebar_theme(int(self.winId()), dark=dark)
        except Exception:
            pass

    def set_token_color(self, token_key: str, hex_color: str) -> None:
        """Atualiza programaticamente um token de cor validado e deriva os secundários."""
        clean_hex = validate_hex_color(hex_color)
        self._draft_overrides[token_key] = clean_hex
        self._draft_tokens = derive_secondary_tokens(
            self._draft_base_tokens, self._draft_overrides
        )
        self._draft_dirty = True
        self._refresh_color_buttons()
        self._refresh_preview(emit_callback=True)

    def _on_pick_color(self, token_key: str) -> None:
        current = QColor(self._draft_tokens[token_key])
        title = _t("theme_editor.pick_color_title", "Escolher cor: {token}", token=token_key)
        chosen = QColorDialog.getColor(current, self, title)
        if not chosen.isValid():
            return
        self.set_token_color(token_key, chosen.name().upper())

    def _on_name_edited(self, _text: str) -> None:
        if not self._updating_ui:
            self._draft_dirty = True

    def _on_saved_combo_changed(self, index: int) -> None:
        if self._updating_ui or index < 0:
            return
        theme_id = str(self._saved_combo.itemData(index) or "")
        spec = self._find_theme(theme_id)
        if spec is not None:
            self._load_custom_theme_into_draft(spec)

    def _on_clone_clicked(self) -> None:
        base_id = str(self._base_combo.currentData() or "dark")
        self._start_new_draft_from_base(base_id)
        self._draft_dirty = True
        self._status_label.setText("")

    def _commit_draft(self) -> CustomThemeSpec | None:
        try:
            spec = self._build_draft_spec()
        except ValueError as exc:
            QMessageBox.warning(
                self,
                _t("theme_editor.error_title", "Tema inválido"),
                str(exc),
            )
            return None

        existing_idx = next(
            (i for i, item in enumerate(self._themes) if item.id == spec.id),
            None,
        )
        if existing_idx is not None:
            self._themes[existing_idx] = spec
        else:
            self._themes.append(spec)
            if spec.id in self._deleted_ids:
                self._deleted_ids.remove(spec.id)

        self._initial_draft_pending = False
        self._editing_id = spec.id
        self._selected_theme_id = spec.id
        self._draft_base_tokens = dict(spec.tokens)
        self._draft_overrides = {}
        self._draft_tokens = dict(spec.tokens)
        self._draft_dirty = False
        self._populate_saved_combo(select_id=spec.id)
        self._populate_base_combo()
        self._status_label.setText(
            _t("theme_editor.saved_status", "Tema '{name}' salvo.", name=spec.name)
        )
        self._refresh_preview(emit_callback=True)
        return spec

    def _on_save_clicked(self) -> None:
        self._commit_draft()

    def _on_delete_clicked(self) -> None:
        target_id = self._editing_id
        if not target_id:
            return
        removed = self._find_theme(target_id)
        removed_name = removed.name if removed is not None else target_id
        self._themes = [item for item in self._themes if item.id != target_id]
        if target_id not in self._deleted_ids:
            self._deleted_ids.append(target_id)
        if self._selected_theme_id == target_id:
            self._selected_theme_id = "dark"
        self._editing_id = None
        self._initial_draft_pending = False
        self._populate_saved_combo()
        self._populate_base_combo()
        if self._themes:
            self._load_custom_theme_into_draft(self._themes[0])
        else:
            self._start_new_draft_from_base("dark", emit_callback=True)
        self._status_label.setText(
            _t(
                "theme_editor.deleted_status",
                "Tema '{name}' excluído.",
                name=removed_name,
            )
        )

    def _on_export_clicked(self) -> None:
        try:
            spec = self._build_draft_spec()
        except ValueError as exc:
            QMessageBox.warning(
                self,
                _t("theme_editor.error_title", "Tema inválido"),
                str(exc),
            )
            return
        default_file = f"{spec.id.removeprefix('custom:')}.json"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            _t("theme_editor.export_dialog_title", "Exportar tema personalizado"),
            default_file,
            _t("theme_editor.json_filter", "Tema JSON (*.json)"),
        )
        if not dest:
            return
        try:
            saved_path = export_theme_json(spec, Path(dest))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                _t("theme_editor.error_title", "Tema inválido"),
                str(exc),
            )
            return
        self._status_label.setText(
            _t(
                "theme_editor.exported_status",
                "Tema exportado para {path}.",
                path=saved_path.name,
            )
        )

    def _on_import_clicked(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self,
            _t("theme_editor.import_dialog_title", "Importar tema personalizado"),
            "",
            _t("theme_editor.json_filter", "Tema JSON (*.json)"),
        )
        if not src:
            return
        try:
            imported = import_theme_json(Path(src), base_tokens=THEMES["dark"].tokens)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                _t("theme_editor.error_title", "Tema inválido"),
                str(exc),
            )
            return

        if imported.id in self._existing_ids():
            unique_id = slugify_custom_theme_id(imported.name, self._existing_ids())
            imported = CustomThemeSpec(
                id=unique_id,
                name=imported.name,
                is_dark=imported.is_dark,
                tokens=dict(imported.tokens),
            )
        self._themes.append(imported)
        self._populate_saved_combo(select_id=imported.id)
        self._populate_base_combo()
        self._load_custom_theme_into_draft(imported)
        self._status_label.setText(
            _t("theme_editor.imported_status", "Tema '{name}' importado.", name=imported.name)
        )

    def _on_apply_clicked(self) -> None:
        if self._draft_dirty or self._initial_draft_pending:
            if self._commit_draft() is None:
                return
        self.result_themes = _clone_theme_list(self._themes)
        self.deleted_ids = list(self._deleted_ids)
        if (
            self._selected_theme_id in BUILTIN_THEME_IDS
            or self._find_theme(self._selected_theme_id) is not None
        ):
            self.selected_theme_id = self._selected_theme_id
        else:
            self.selected_theme_id = "dark"
        self._preview_reverted = True  # Accepted; keep applied state
        self.accept()

    def _revert_preview(self) -> None:
        if self._preview_reverted:
            return
        self._preview_reverted = True
        if self._preview_callback is not None:
            self._preview_callback(None)

    def reject(self) -> None:
        self.result_themes = _clone_theme_list(self._initial_themes)
        self.selected_theme_id = self._initial_active_id
        self.deleted_ids = []
        self._revert_preview()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.result() != int(QDialog.DialogCode.Accepted):
            self._revert_preview()
        super().closeEvent(event)


__all__ = ["EDITABLE_TOKEN_KEYS", "ThemeEditorDialog"]
