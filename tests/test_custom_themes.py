"""Testes unitários do motor de temas customizados (3.14), WCAG 2.1 e ThemeEditorDialog."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from macker.core.i18n import get_language  # noqa: F401
from macker.models.config import VALID_THEMES
from macker.models.custom_theme import (
    BUILTIN_THEME_IDS,
    MAX_CUSTOM_THEME_FILE_BYTES,
    REQUIRED_THEME_TOKEN_KEYS,
    CustomThemeSpec,
    check_theme_contrast,
    contrast_ratio,
    derive_secondary_tokens,
    export_theme_json,
    import_theme_json,
    infer_is_dark,
    is_valid_custom_theme_id,
    pick_accessible_accent_fg,
    relative_luminance,
    slugify_custom_theme_id,
    validate_hex_color,
)
from macker.ui.theme import THEMES
from macker.ui.theme_editor_dialog import ThemeEditorDialog


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_sample_tokens(base: str = "dark") -> dict[str, str]:
    return dict(THEMES[base].tokens)  # type: ignore[index]


def test_required_token_keys_match_theme_py_exact_29() -> None:
    assert len(REQUIRED_THEME_TOKEN_KEYS) == 29
    assert REQUIRED_THEME_TOKEN_KEYS == set(THEMES["dark"].tokens.keys())
    for theme_id in VALID_THEMES:
        assert set(THEMES[theme_id].tokens.keys()) == REQUIRED_THEME_TOKEN_KEYS


def test_custom_theme_module_is_pure_python_without_pyside6_or_native() -> None:
    module_path = Path(__file__).resolve().parents[1] / "src" / "macker" / "models" / "custom_theme.py"
    code = (
        "import importlib.util, sys; "
        f"spec = importlib.util.spec_from_file_location('custom_theme_isolated', {str(module_path)!r}); "
        "mod = importlib.util.module_from_spec(spec); "
        "sys.modules[spec.name] = mod; "
        "spec.loader.exec_module(mod); "
        "bad = [m for m in sys.modules if m.startswith(('PySide6', 'macker.native'))]; "
        "assert not bad, f'Forbidden imports: {bad}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_hex_color_validation_rejects_3_8_digits_invalid_and_qss_injection() -> None:
    assert validate_hex_color("#000000") == "#000000"
    assert validate_hex_color("#a1b2c3") == "#A1B2C3"
    assert validate_hex_color("#FfFfFf") == "#FFFFFF"

    invalid_values: list[object] = [
        "#FFF",
        "#abc",
        "#11223380",
        "#11223344",
        "112233",
        "red",
        "rgb(0,0,0)",
        "#112233; } * { color: red; }",
        "#112233\n",
        " #112233",
        "#112233 ",
        "#11223G",
        "#11\x003344",
        "",
        None,
        123456,
        ["#112233"],
    ]
    for bad in invalid_values:
        with pytest.raises(ValueError):
            validate_hex_color(bad)


def test_wcag_21_relative_luminance_and_contrast_ratio_exact_boundaries() -> None:
    assert relative_luminance("#000000") == pytest.approx(0.0, abs=1e-12)
    assert relative_luminance("#FFFFFF") == pytest.approx(1.0, abs=1e-12)

    # Fronteira do limiar linear WCAG 2.1 (0.04045):
    # canal 10 -> 10/255 = 0.039215... <= 0.04045 (ramo linear c / 12.92)
    lum_10 = (10 / 255.0) / 12.92
    assert relative_luminance("#0A0A0A") == pytest.approx(lum_10, abs=1e-12)

    # canal 11 -> 11/255 = 0.043137... > 0.04045 (ramo gama ((c + 0.055)/1.055)^2.4)
    c11 = 11 / 255.0
    lum_11 = ((c11 + 0.055) / 1.055) ** 2.4
    assert relative_luminance("#0B0B0B") == pytest.approx(lum_11, abs=1e-12)

    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, abs=1e-9)
    assert contrast_ratio("#FFFFFF", "#000000") == pytest.approx(21.0, abs=1e-9)
    assert contrast_ratio("#3B82F6", "#3B82F6") == pytest.approx(1.0, abs=1e-9)

    # Fronteira WCAG AA 4.5:1: #767676 sobre #FFFFFF tem ~4.54:1 (passa)
    # e #777777 sobre #FFFFFF tem ~4.48:1 (abaixo de 4.5:1)
    assert contrast_ratio("#767676", "#FFFFFF") >= 4.5
    assert contrast_ratio("#777777", "#FFFFFF") < 4.5

    assert pick_accessible_accent_fg("#0F172A") == "#FFFFFF"
    assert pick_accessible_accent_fg("#FACC15") == "#111113"

    assert infer_is_dark("#141416") is True
    assert infer_is_dark("#F4F4F6") is False

    # Token set de alto contraste passa nos 3 pares WCAG 2.1 AA (>= 4.5:1)
    good_tokens = _make_sample_tokens("light")
    assert check_theme_contrast(good_tokens) == []

    # O accent azul padrão (#3B82F6) com texto branco (#FFFFFF) tem ~3.68:1 (< 4.5:1)
    dark_warnings = check_theme_contrast(_make_sample_tokens("dark"))
    assert any("accent_fg/accent" in w for w in dark_warnings)

    bad_tokens = _make_sample_tokens("dark")
    bad_tokens["text"] = "#222226"
    bad_tokens["bg_surface"] = "#1C1C20"
    warnings = check_theme_contrast(bad_tokens)
    assert any("text/bg_surface" in w for w in warnings)


def test_custom_theme_cannot_collide_with_eight_builtins_or_mutate_themes_dict() -> None:
    snapshot_keys = set(THEMES.keys())
    assert len(VALID_THEMES) == 8
    assert snapshot_keys == set(VALID_THEMES)
    assert BUILTIN_THEME_IDS == set(VALID_THEMES)

    for builtin in BUILTIN_THEME_IDS:
        assert is_valid_custom_theme_id(builtin) is False
        assert is_valid_custom_theme_id(f"custom:{builtin}") is False
        slug = slugify_custom_theme_id(builtin)
        assert is_valid_custom_theme_id(slug) is True
        assert slug != builtin

    for reserved in ("CON", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "LPT9"):
        assert is_valid_custom_theme_id(f"custom:{reserved.lower()}") is False
        slug = slugify_custom_theme_id(reserved)
        assert is_valid_custom_theme_id(slug) is True

    # Outros IDs inválidos
    for bad_id in (
        "",
        "custom:",
        "custom:-abc",
        "custom:_abc",
        "custom:Upper",
        "custom:a b",
        "custom:../evil",
        "custom:a;b",
        "custom:a\n",
        "custom:" + "a" * 49,
        "other:abc",
        123,
    ):
        assert is_valid_custom_theme_id(bad_id) is False

    assert is_valid_custom_theme_id("custom:a") is True
    assert is_valid_custom_theme_id("custom:meu_tema-1") is True
    assert is_valid_custom_theme_id("custom:" + "a" * 48) is True

    existing = {"custom:cyber-neon"}
    generated = slugify_custom_theme_id("Cyber Neon", existing)
    assert generated == "custom:cyber-neon-2"
    assert is_valid_custom_theme_id(generated) is True

    # Construir um CustomThemeSpec não muta THEMES
    tokens = _make_sample_tokens("dark")
    spec = CustomThemeSpec(id="custom:cyber-neon", name="Cyber Neon", is_dark=True, tokens=tokens)
    spec.tokens["accent"] = "#00FFAA"
    assert set(THEMES.keys()) == snapshot_keys
    assert THEMES["dark"].tokens["accent"] == "#3B82F6"


def test_custom_theme_roundtrip_and_export_import_json_atomic(tmp_path: Path) -> None:
    base_tokens = _make_sample_tokens("dark")
    derived = derive_secondary_tokens(
        base_tokens,
        {"bg_app": "#0E1018", "accent": "#FACC15", "bg_surface": "#181C28"},
    )
    assert set(derived.keys()) == REQUIRED_THEME_TOKEN_KEYS
    assert derived["accent_fg"] == "#111113"
    assert all(validate_hex_color(v) == v for v in derived.values())

    spec = CustomThemeSpec(
        id="custom:solar-gold",
        name="Solar Gold",
        is_dark=infer_is_dark(derived["bg_app"]),
        tokens=derived,
    )
    payload = spec.to_dict()
    restored = CustomThemeSpec.from_dict(payload)
    assert restored == spec

    # Export atômico sem .tmp residual
    dest = tmp_path / "solar_gold.json"
    out_path = export_theme_json(spec, dest)
    assert out_path == dest
    assert dest.exists()
    leftovers = list(tmp_path.glob("*.tmp"))
    assert leftovers == []

    imported = import_theme_json(dest, base_tokens=base_tokens)
    assert imported == spec

    # Suporte a UTF-8 com BOM (utf-8-sig)
    bom_path = tmp_path / "solar_bom.json"
    bom_path.write_text(json.dumps(payload, indent=2), encoding="utf-8-sig")
    assert import_theme_json(bom_path, base_tokens=base_tokens) == spec


def test_import_rejects_malformed_oversized_and_qss_injection_json(tmp_path: Path) -> None:
    base_tokens = _make_sample_tokens("dark")

    # > 64 KB
    oversized = tmp_path / "big.json"
    oversized.write_bytes(b" " * (MAX_CUSTOM_THEME_FILE_BYTES + 1))
    with pytest.raises(ValueError):
        import_theme_json(oversized, base_tokens=base_tokens)

    # JSON quebrado
    broken = tmp_path / "broken.json"
    broken.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError):
        import_theme_json(broken, base_tokens=base_tokens)

    # Raiz não-objeto
    array_root = tmp_path / "array.json"
    array_root.write_text('["not", "object"]', encoding="utf-8")
    with pytest.raises(ValueError):
        import_theme_json(array_root, base_tokens=base_tokens)

    # Injeção QSS em token
    evil_tokens = dict(base_tokens)
    evil_tokens["accent"] = "#112233; } * { background: url(evil);"
    qss_file = tmp_path / "qss.json"
    qss_file.write_text(
        json.dumps({"id": "custom:evil", "name": "Evil", "is_dark": True, "tokens": evil_tokens}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_theme_json(qss_file, base_tokens=base_tokens)

    # Path traversal no ID
    trav_file = tmp_path / "trav.json"
    trav_file.write_text(
        json.dumps({"id": "custom:../../pwn", "name": "Pwn", "is_dark": True, "tokens": base_tokens}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_theme_json(trav_file, base_tokens=base_tokens)

    # Token desconhecido
    extra_tokens = dict(base_tokens)
    extra_tokens["injected_key"] = "#FFFFFF"
    extra_file = tmp_path / "extra.json"
    extra_file.write_text(
        json.dumps({"id": "custom:extra", "name": "Extra", "is_dark": True, "tokens": extra_tokens}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_theme_json(extra_file, base_tokens=base_tokens)

    # Campo topo inesperado
    top_extra = tmp_path / "top_extra.json"
    top_extra.write_text(
        json.dumps(
            {
                "id": "custom:ok",
                "name": "Ok",
                "is_dark": True,
                "tokens": base_tokens,
                "__proto__": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_theme_json(top_extra, base_tokens=base_tokens)

    # Nome com caractere de controle
    ctrl_name = tmp_path / "ctrl.json"
    ctrl_name.write_text(
        json.dumps({"id": "custom:ctrl", "name": "Bad\x00Name", "is_dark": True, "tokens": base_tokens}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_theme_json(ctrl_name, base_tokens=base_tokens)

    # UTF-8 inválido
    bad_utf8 = tmp_path / "bad_utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(ValueError):
        import_theme_json(bad_utf8, base_tokens=base_tokens)


def test_theme_editor_dialog_standalone_clone_save_apply_cancel(qapp: QApplication) -> None:
    previews: list[CustomThemeSpec | None] = []

    def _on_preview(spec: CustomThemeSpec | None) -> None:
        previews.append(spec)

    # 1. Cancelar reverte preview e não altera result_themes
    dlg_cancel = ThemeEditorDialog(
        [],
        active_theme_id="dark",
        preview_callback=_on_preview,
    )
    dlg_cancel._on_clone_clicked()
    dlg_cancel._name_edit.setText("Temp Cancel")
    dlg_cancel.set_token_color("accent", "#FACC15")
    assert previews[-1] is not None
    assert previews[-1].tokens["accent_fg"] == "#111113"
    dlg_cancel.reject()
    assert previews[-1] is None
    assert dlg_cancel.result_themes == []
    assert dlg_cancel.deleted_ids == []
    assert dlg_cancel.selected_theme_id == "dark"

    # 2. Clonar, alterar cor (incluindo checagem de contraste WCAG), salvar e aplicar
    dlg_save = ThemeEditorDialog([], active_theme_id="nord")
    dlg_save._on_clone_clicked()
    dlg_save._name_edit.setText("Ocean Gold")
    dlg_save.set_token_color("bg_app", "#F8FAFC")
    assert dlg_save._build_draft_spec().is_dark is False
    dlg_save.set_token_color("text", "#F1F5F9")
    dlg_save.set_token_color("bg_surface", "#FFFFFF")
    assert "4.5:1" in dlg_save._contrast_label.text()
    dlg_save.set_token_color("text", "#0F172A")
    assert "AA OK" in dlg_save._contrast_label.text()
    dlg_save._on_save_clicked()
    dlg_save._on_apply_clicked()
    assert len(dlg_save.result_themes) == 1
    created = dlg_save.result_themes[0]
    assert created.id == "custom:ocean-gold"
    assert dlg_save.selected_theme_id == created.id
    assert dlg_save.deleted_ids == []

    # 3. Excluir tema customizado ativo volta selected_theme_id para "dark"
    dlg_del = ThemeEditorDialog([created], active_theme_id=created.id)
    dlg_del._on_delete_clicked()
    dlg_del._on_apply_clicked()
    assert dlg_del.result_themes == []
    assert dlg_del.deleted_ids == [created.id]
    assert dlg_del.selected_theme_id == "dark"


def test_theme_editor_dialog_imports_no_forbidden_qt_modules(qapp: QApplication) -> None:
    forbidden = (
        "PySide6.QtCharts",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.QtWebEngine",
        "PySide6.QtOpenGL",
        "PySide6.QtSvg",
        "yaml",
        "psutil",
    )
    loaded_bad = [
        mod
        for mod in sys.modules
        if any(mod == prefix or mod.startswith(prefix + ".") for prefix in forbidden)
    ]
    assert loaded_bad == []
