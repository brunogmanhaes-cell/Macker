"""Smoke tests headless (offscreen) da UI v3.7.0."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QDialog

from macker.core.backup_manager import create_backup, list_backups
from macker.core.editor import TimelineItem
from macker.core.i18n import EN_US, PT_BR, set_language
from macker.core.pack_exporter import PACK_EXTENSION
from macker.core.storage import save_macro
from macker.models import (
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    SubLoopBlock,
    TimelineMarker,
    WaitAction,
)
from macker.ui.action_inspector_panel import (
    PAGE_KEYBOARD,
    PAGE_MARKER,
    PAGE_MULTI,
    PAGE_MOUSE,
    PAGE_NOTES,
    PAGE_SUB_LOOP,
    PAGE_WAIT,
    ActionInspectorPanel,
)
from macker.ui.backup_restore_dialog import BackupRestoreDialog
from macker.ui.macro_tab import SimplifyMouseDialog
from macker.ui.main_window import MainWindow
from macker.ui.mouse_path_preview import MousePathPreview
from macker.ui.pack_dialog import PackDialog
from macker.ui.templates_dialog import TemplatesDialog
from macker.ui.timeline_canvas import TimelineCanvasWidget

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")

FORBIDDEN_QT_MODULES = (
    "PySide6.QtCharts",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg",
    "PySide6.QtNetwork",
)

EXPECTED_V37_COMMANDS = {
    "action.play_from_playhead",
    "action.toggle_inspector",
    "action.chord_text_dialog",
    "action.add_wait",
    "action.add_sub_loop",
    "action.add_marker",
    "action.staircase_selected",
    "action.stretch_selected",
    "action.share_copy_code",
    "action.share_import_code",
    "action.open_templates",
    "action.open_pack_dialog",
    "action.open_backups",
    "action.toggle_lock",
}


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    assert isinstance(app, QApplication)
    return app


def _patch_isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    user_data = tmp_path / "userdata"
    cfg_file = user_data / "config.json"
    lib_dir = user_data / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    backups_dir = user_data / "backups"
    monkeypatch.setattr("macker.core.app_paths.get_user_data_dir", lambda: user_data)
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    monkeypatch.setattr("macker.core.backup_manager.get_backups_dir", lambda: backups_dir)
    return cfg_file


def _send_mouse(
    canvas: TimelineCanvasWidget,
    event_type: QEvent.Type,
    pos: QPointF,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton | None = None,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    if buttons is None:
        buttons = (
            Qt.MouseButton.NoButton if event_type == QEvent.Type.MouseButtonRelease else button
        )
    ev = QMouseEvent(
        event_type,
        pos,
        pos,
        button,
        buttons,
        modifiers,
    )
    QApplication.sendEvent(canvas.viewport(), ev)


def _kb_item(
    item_id: str,
    vk_code: int,
    key_name: str,
    start_ms: int,
    duration_ms: int,
) -> TimelineItem:
    act = KeyboardAction(
        id=item_id,
        vk_code=vk_code,
        scan_code=0x1E,
        key_name=key_name,
        start_ms=start_ms,
        duration_ms=duration_ms,
    )
    return TimelineItem(
        item_id=act.id,
        category="keyboard",
        label=act.key_name,
        start_ms=act.start_ms,
        duration_ms=act.duration_ms,
        editable=True,
        is_live=False,
        keyboard_action=act,
    )


def _wait_item(item_id: str, start_ms: int, duration_ms: int, label: str = "Pausa") -> TimelineItem:
    wt = WaitAction(
        id=item_id,
        start_ms=start_ms,
        duration_ms=duration_ms,
        jitter_ms=10,
        label=label,
    )
    return TimelineItem(
        item_id=wt.id,
        category="wait",
        label=wt.label or "Wait",
        start_ms=wt.start_ms,
        duration_ms=wt.duration_ms,
        editable=True,
        is_live=False,
        wait_action=wt,
    )


def _ms_item(item_id: str, timestamp_ms: int, x: int = 10, y: int = 20) -> TimelineItem:
    ev = MouseEvent(
        id=item_id,
        event_type="down",
        timestamp_ms=timestamp_ms,
        x=x,
        y=y,
        button="left",
    )
    return TimelineItem(
        item_id=ev.id,
        category="mouse",
        label=ev.describe(),
        start_ms=ev.timestamp_ms,
        duration_ms=None,
        editable=False,
        is_live=False,
        mouse_event=ev,
    )


def test_i18n_exact_pt_br_en_us_parity_v37() -> None:
    pt_keys = set(PT_BR.keys())
    en_keys = set(EN_US.keys())
    assert pt_keys == en_keys
    assert len(pt_keys) > 0

    for key in pt_keys:
        pt_val = PT_BR[key]
        en_val = EN_US[key]
        assert isinstance(pt_val, str) and pt_val.strip(), f"Empty PT_BR key: {key}"
        assert isinstance(en_val, str) and en_val.strip(), f"Empty EN_US key: {key}"
        assert set(_PLACEHOLDER_RE.findall(pt_val)) == set(
            _PLACEHOLDER_RE.findall(en_val)
        ), f"Placeholder mismatch for {key}"


def test_timeline_canvas_v37_features_and_lock(qt_app: QApplication) -> None:
    canvas = TimelineCanvasWidget(theme="dark")
    canvas.resize(760, 260)
    canvas.show()
    qt_app.processEvents()

    kb1 = _kb_item("kb_1", 0x41, "A", 100, 120)
    kb2 = _kb_item("kb_2", 0x42, "B", 160, 140)
    ms1 = _ms_item("ms_1", 150)

    # Sem WaitAction -> raia "wait" NÃO deve existir.
    canvas.set_items([kb1, kb2, ms1])
    assert not canvas.has_wait_lane()
    assert canvas.has_mouse_lane()

    # Com WaitAction -> raia "wait" é criada explicitamente.
    wt1 = _wait_item("wt_1", 320, 100, "Wait A")
    canvas.set_items([kb1, kb2, wt1, ms1])
    assert canvas.has_wait_lane()

    # Playhead
    playhead_events: list[int] = []
    canvas.playhead_changed.connect(playhead_events.append)
    canvas.set_playhead_ms(-25)
    assert canvas.playhead_ms() == 0
    canvas.set_playhead_ms(250, auto_scroll=True)
    assert canvas.playhead_ms() == 250
    canvas.set_playhead_ms(None)
    assert canvas.playhead_ms() is None

    # Intervalo [A..B]
    canvas.set_range_selection(400, 120)
    assert canvas.range_selection() == (120, 400)
    canvas.set_range_selection(200, 200)
    assert canvas.range_selection() is None
    canvas.set_range_selection(50, 350)
    assert canvas.range_selection() == (50, 350)
    canvas.clear_range_selection()
    assert canvas.range_selection() is None

    # Marcadores e sub-loops
    marker = TimelineMarker(id="mk_1", time_ms=200, label="Ponto", color="#3B82F6")
    sub_loop = SubLoopBlock(id="sl_1", start_ms=80, end_ms=420, repeats=3, label="Ciclo")
    canvas.set_markers([marker])
    canvas.set_sub_loops([sub_loop])
    qt_app.processEvents()

    marker_hits: list[str] = []
    sub_loop_hits: list[str] = []
    marker_adds: list[int] = []
    canvas.marker_selected.connect(marker_hits.append)
    canvas.sub_loop_selected.connect(sub_loop_hits.append)
    canvas.marker_add_requested.connect(marker_adds.append)

    mk_rect = canvas._marker_flag_rect(marker)
    _send_mouse(canvas, QEvent.Type.MouseButtonPress, mk_rect.center())
    _send_mouse(canvas, QEvent.Type.MouseButtonRelease, mk_rect.center())
    assert marker_hits == ["mk_1"]

    sl_rect = canvas._sub_loop_badge_rect(sub_loop)
    _send_mouse(canvas, QEvent.Type.MouseButtonPress, sl_rect.center())
    _send_mouse(canvas, QEvent.Type.MouseButtonRelease, sl_rect.center())
    assert sub_loop_hits == ["sl_1"]

    # Clique em área livre da régua posiciona o playhead.
    ruler_empty = QPointF(canvas.lane_header_width + 120.0, canvas.ruler_height * 0.5)
    _send_mouse(canvas, QEvent.Type.MouseButtonPress, ruler_empty)
    _send_mouse(canvas, QEvent.Type.MouseButtonRelease, ruler_empty)
    assert playhead_events and canvas.playhead_ms() == playhead_events[-1]

    # Marquee drag seleciona barras editáveis (teclado + wait), ignorando mouse.
    r1 = canvas.bar_rect_for_action("kb_1")
    r2 = canvas.bar_rect_for_action("kb_2")
    assert r1 is not None and r2 is not None
    start_pt = QPointF(canvas.lane_header_width + 2.0, canvas.ruler_height + 2.0)
    end_pt = QPointF(
        max(r1.right(), r2.right()) + 80.0,
        canvas.height() - 4.0,
    )
    canvas.set_selected_ids([], emit=False)
    _send_mouse(canvas, QEvent.Type.MouseButtonPress, start_pt)
    _send_mouse(canvas, QEvent.Type.MouseMove, end_pt, buttons=Qt.MouseButton.LeftButton)
    _send_mouse(canvas, QEvent.Type.MouseButtonRelease, end_pt)
    sel = set(canvas.selected_ids())
    assert {"kb_1", "kb_2", "wt_1"}.issubset(sel)
    assert "ms_1" not in sel

    # Cadeado desabilita drag/edit/delete mas mantém seleção e playhead.
    committed: list[tuple[str, int, int]] = []
    deleted: list[bool] = []
    canvas.timing_committed.connect(lambda aid, s, d: committed.append((aid, s, d)))
    canvas.delete_requested.connect(lambda: deleted.append(True))

    canvas.set_locked(True)
    assert canvas.is_locked()
    canvas.set_selected_ids(["kb_1"], emit=False)
    canvas.set_playhead_ms(180)
    assert canvas.selected_ids() == ["kb_1"]
    assert canvas.playhead_ms() == 180

    drag_start = r1.center()
    drag_end = QPointF(drag_start.x() + 60.0, drag_start.y())
    _send_mouse(canvas, QEvent.Type.MouseButtonPress, drag_start)
    _send_mouse(canvas, QEvent.Type.MouseMove, drag_end, buttons=Qt.MouseButton.LeftButton)
    _send_mouse(canvas, QEvent.Type.MouseButtonRelease, drag_end)

    del_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(canvas, del_ev)

    assert committed == []
    assert deleted == []

    # Paint offscreen sem erros e sem módulos Qt proibidos.
    pix = canvas.grab()
    assert not pix.isNull()
    for mod_name in FORBIDDEN_QT_MODULES:
        assert mod_name not in sys.modules, f"Forbidden Qt module imported: {mod_name}"

    canvas.close()


def test_action_inspector_panel_pages_read_only_and_signals(qt_app: QApplication) -> None:
    set_language("en_US")
    panel = ActionInspectorPanel(theme="dark")
    panel.show()
    qt_app.processEvents()

    notes_emitted: list[str] = []
    kb_emitted: list[tuple[str, int, int]] = []
    wait_emitted: list[tuple[str, int, int, int, str]] = []
    sl_emitted: list[tuple[str, int, int, int, str]] = []
    sl_deleted: list[str] = []
    mk_emitted: list[tuple[str, int, str, str]] = []
    mk_deleted: list[str] = []
    stair_emitted: list[int] = []
    stretch_emitted: list[float] = []
    shift_emitted: list[int] = []

    panel.notes_changed.connect(notes_emitted.append)
    panel.keyboard_updated.connect(lambda i, s, d: kb_emitted.append((i, s, d)))
    panel.wait_updated.connect(lambda i, s, d, j, lbl: wait_emitted.append((i, s, d, j, lbl)))
    panel.sub_loop_updated.connect(
        lambda i, s, e, r, lbl: sl_emitted.append((i, s, e, r, lbl))
    )
    panel.sub_loop_deleted.connect(sl_deleted.append)
    panel.marker_updated.connect(lambda i, t, lbl, c: mk_emitted.append((i, t, lbl, c)))
    panel.marker_deleted.connect(mk_deleted.append)
    panel.staircase_requested.connect(stair_emitted.append)
    panel.stretch_requested.connect(stretch_emitted.append)
    panel.shift_requested.connect(shift_emitted.append)

    # Page 0: Notes
    panel.show_notes("hello")
    assert panel._stack.currentIndex() == PAGE_NOTES
    panel._notes_edit.setPlainText("updated note")
    panel._notes_apply_btn.click()
    assert notes_emitted == ["updated note"]

    # Page 1: Keyboard
    kb = KeyboardAction(id="kb1", vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=10, duration_ms=90)
    panel.show_keyboard(kb)
    assert panel._stack.currentIndex() == PAGE_KEYBOARD
    panel._kb_start_spin.setValue(40)
    panel._kb_duration_spin.setValue(120)
    panel._kb_apply_btn.click()
    assert kb_emitted == [("kb1", 40, 120)]

    # Page 2: Wait
    wt = WaitAction(id="wt1", start_ms=50, duration_ms=200, jitter_ms=15, label="pause")
    panel.show_wait(wt)
    assert panel._stack.currentIndex() == PAGE_WAIT
    panel._wait_label_edit.setText("wait2")
    panel._wait_apply_btn.click()
    assert wait_emitted == [("wt1", 50, 200, 15, "wait2")]

    # Page 3: Sub-loop (+ validação de intervalo)
    sl = SubLoopBlock(id="sl1", start_ms=100, end_ms=500, repeats=3, label="loop")
    panel.show_sub_loop(sl)
    assert panel._stack.currentIndex() == PAGE_SUB_LOOP
    panel._sl_end_spin.setValue(50)
    panel._sl_apply_btn.click()
    assert sl_emitted == []
    assert not panel._sl_error_label.isHidden()
    panel._sl_end_spin.setValue(600)
    panel._sl_repeats_spin.setValue(4)
    panel._sl_apply_btn.click()
    assert sl_emitted == [("sl1", 100, 600, 4, "loop")]
    panel._sl_delete_btn.click()
    assert sl_deleted == ["sl1"]

    # Page 4: Marker (+ validação de label vazio)
    mk = TimelineMarker(id="mk1", time_ms=250, label="mark", color="#3B82F6")
    panel.show_marker(mk)
    assert panel._stack.currentIndex() == PAGE_MARKER
    panel._mk_label_edit.setText("   ")
    panel._mk_apply_btn.click()
    assert mk_emitted == []
    assert not panel._mk_error_label.isHidden()
    panel._mk_label_edit.setText("goal")
    panel._mk_color_edit.setText("#10b981")
    panel._mk_apply_btn.click()
    assert mk_emitted == [("mk1", 250, "goal", "#10B981")]
    panel._mk_delete_btn.click()
    assert mk_deleted == ["mk1"]

    # Page 5: Mouse (somente leitura)
    ev = MouseEvent(id="ms1", event_type="wheel", timestamp_ms=300, x=10, y=20, wheel_delta=-120)
    panel.show_mouse(ev)
    assert panel._stack.currentIndex() == PAGE_MOUSE
    assert "wheel" in panel._ms_type_val.text()
    assert "-120" in panel._ms_wheel_val.text()

    # Page 6: Multi
    panel.show_multi(3)
    assert panel._stack.currentIndex() == PAGE_MULTI
    panel._multi_stair_spin.setValue(35)
    panel._multi_stair_btn.click()
    panel._multi_stretch_spin.setValue(2.0)
    panel._multi_stretch_btn.click()
    panel._multi_shift_spin.setValue(-50)
    panel._multi_shift_btn.click()
    assert stair_emitted == [35]
    assert stretch_emitted == [2.0]
    assert shift_emitted == [-50]

    # Read-only gating
    panel.set_read_only(True)
    assert panel._notes_edit.isReadOnly()
    assert not panel._notes_apply_btn.isEnabled()
    assert not panel._kb_apply_btn.isEnabled()
    assert not panel._wait_apply_btn.isEnabled()
    assert not panel._sl_delete_btn.isEnabled()
    assert not panel._mk_delete_btn.isEnabled()
    assert not panel._multi_stair_btn.isEnabled()

    panel.show_keyboard(kb)
    panel._emit_keyboard_updated()
    assert len(kb_emitted) == 1

    panel.close()


def test_mouse_path_preview_and_simplify_dialog_edge_cases(qt_app: QApplication) -> None:
    preview = MousePathPreview(theme="dark")
    preview.resize(320, 180)
    preview.show()

    # Vazio
    preview.set_paths([], [])
    assert not preview.grab().isNull()

    # 1 ponto
    one_pt = [MouseEvent(event_type="move", timestamp_ms=0, x=50, y=50)]
    preview.set_paths(one_pt, one_pt)
    assert not preview.grab().isNull()

    # Bounding box colapsado (mesmo x/y, linha horizontal, linha vertical)
    same_xy = [
        MouseEvent(event_type="down", timestamp_ms=0, x=10, y=10, button="left"),
        MouseEvent(event_type="up", timestamp_ms=20, x=10, y=10, button="left"),
    ]
    preview.set_paths(same_xy, same_xy)
    assert not preview.grab().isNull()

    horiz = [
        MouseEvent(event_type="move", timestamp_ms=0, x=-100, y=50),
        MouseEvent(event_type="wheel", timestamp_ms=10, x=200, y=50, wheel_delta=120),
    ]
    preview.set_paths(horiz, horiz)
    assert not preview.grab().isNull()

    vert = [
        MouseEvent(event_type="move", timestamp_ms=0, x=50, y=-100),
        MouseEvent(event_type="move", timestamp_ms=10, x=50, y=200),
    ]
    preview.set_paths(vert, vert)
    assert not preview.grab().isNull()

    # Coordenadas negativas dentro do SimplifyMouseDialog com live update
    zigzag = [
        MouseEvent(event_type="down", timestamp_ms=0, x=-500, y=-200, button="left"),
        MouseEvent(event_type="move", timestamp_ms=10, x=-250, y=-198),
        MouseEvent(event_type="move", timestamp_ms=20, x=0, y=-202),
        MouseEvent(event_type="move", timestamp_ms=30, x=250, y=-199),
        MouseEvent(event_type="up", timestamp_ms=40, x=500, y=-200, button="left"),
    ]
    dlg = SimplifyMouseDialog(zigzag, theme="dark")
    dlg.show()
    qt_app.processEvents()
    assert isinstance(dlg._path_preview, MousePathPreview)

    dlg._slider.setValue(80)
    qt_app.processEvents()
    assert dlg.epsilon_px() == pytest.approx(8.0)
    assert not dlg._path_preview.grab().isNull()

    dlg._spin.setValue(1.5)
    qt_app.processEvents()
    assert dlg._slider.value() == 15
    assert dlg.epsilon_px() == pytest.approx(1.5)
    assert not dlg._path_preview.grab().isNull()

    dlg.close()
    preview.close()


def test_templates_dialog_filter_and_select(qt_app: QApplication) -> None:
    set_language("en_US")
    dlg = TemplatesDialog(theme="dark")
    dlg.show()
    qt_app.processEvents()

    total = dlg._list.count()
    assert total >= 7

    # Filtra por categoria "mouse"
    idx = dlg._category_combo.findData("mouse")
    assert idx >= 0
    dlg._category_combo.setCurrentIndex(idx)
    qt_app.processEvents()
    assert 0 < dlg._list.count() < total

    dlg._use_selected()
    assert dlg.result() == QDialog.DialogCode.Accepted
    selected = dlg.selected_document()
    assert isinstance(selected, MacroDocument)
    assert not selected.is_empty

    dlg._on_cancel()
    assert dlg.selected_document() is None
    dlg.close()


def test_backup_restore_dialog_empty_valid_and_traversal(tmp_path: Path) -> None:
    set_language("en_US")
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    macro_path = tmp_path / "macros" / "demo.macker.json"

    empty_dlg = BackupRestoreDialog(
        source_path=macro_path,
        backups_dir=backups_dir,
        theme="dark",
    )
    empty_dlg.show()
    assert empty_dlg._table.rowCount() == 0
    assert not empty_dlg._empty_label.isHidden()
    assert not empty_dlg._restore_btn.isEnabled()
    empty_dlg.close()

    doc = MacroDocument(
        name="Demo V1",
        keyboard_actions=[
            KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=0, duration_ms=50)
        ],
    )
    save_macro(doc, macro_path, create_backup=False)
    create_backup(macro_path, backups_dir=backups_dir)

    dlg = BackupRestoreDialog(
        source_path=macro_path,
        backups_dir=backups_dir,
        theme="dark",
    )
    dlg.show()
    assert dlg._table.rowCount() == 1
    assert dlg._restore_btn.isEnabled()
    restored = dlg.restore_selected()
    assert restored is not None and restored.name == "Demo V1"
    dlg.close()

    # Caminho fora de backups/ é recusado com erro visível.
    from macker.core.backup_manager import BackupEntry

    bad_entry = BackupEntry(
        path=macro_path,
        source_name="demo.macker.json",
        created_iso="2026-12-30T00:00:00Z",
        size_bytes=128,
        event_count=1,
    )
    bad_dlg = BackupRestoreDialog(entries=[bad_entry], backups_dir=backups_dir, theme="dark")
    bad_dlg.show()
    assert bad_dlg.restore_selected() is None
    assert not bad_dlg._error_label.isHidden()
    bad_dlg.close()
    assert list_backups(macro_path, backups_dir=backups_dir)


def test_pack_dialog_export_inspect_restore_smoke(tmp_path: Path) -> None:
    set_language("en_US")
    macros_dir = tmp_path / "macros"
    macro_file = macros_dir / "packme.macker.json"
    cfg_file = tmp_path / "config.json"
    meta_file = tmp_path / "library_meta.json"
    save_macro(
        MacroDocument(
            name="PackMe",
            keyboard_actions=[
                KeyboardAction(vk_code=0x42, scan_code=0x30, key_name="B", start_ms=0, duration_ms=40)
            ],
        ),
        macro_file,
        create_backup=False,
    )
    cfg_file.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    meta_file.write_text(json.dumps({"favorites": []}), encoding="utf-8")

    pack_path = tmp_path / f"ui_test{PACK_EXTENSION}"
    dlg = PackDialog(
        macros_dir=macros_dir,
        config_path=cfg_file,
        library_meta_path=meta_file,
        theme="dark",
    )
    dlg.show()
    dlg._exp_dest_edit.setText(str(pack_path))
    manifest = dlg.export_current()
    assert manifest is not None
    assert pack_path.is_file()
    assert dlg.last_error == ""

    # Restaura em pasta limpa
    restore_macros = tmp_path / "restored_macros"
    restore_dlg = PackDialog(
        macros_dir=restore_macros,
        config_path=tmp_path / "restored_config.json",
        library_meta_path=tmp_path / "restored_meta.json",
        theme="dark",
    )
    restore_dlg.show()
    inspected = restore_dlg.inspect_path(pack_path)
    assert inspected is not None
    assert restore_dlg._res_table.rowCount() == len(manifest.entries)

    res = restore_dlg.restore_current()
    assert res is not None
    assert len(res.restored_files) == len(manifest.entries)
    assert (restore_macros / "packme.macker.json").is_file()

    # Arquivo inválido seta last_error
    bad_zip = tmp_path / f"bad{PACK_EXTENSION}"
    bad_zip.write_bytes(b"corrupt")
    assert restore_dlg.inspect_path(bad_zip) is None
    assert restore_dlg.last_error != ""

    dlg.close()
    restore_dlg.close()


def test_main_window_v37_commands_inspector_persistence_and_shutdown(
    qt_app: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg_file = _patch_isolated_paths(tmp_path, monkeypatch)
    set_language("en_US")

    win = MainWindow(enable_hooks=False)
    try:
        win.show()
        qt_app.processEvents()

        cmd_ids = {item.id for item in win._command_registry.collect()}
        assert EXPECTED_V37_COMMANDS.issubset(cmd_ids)

        assert not win._config.inspector_visible
        win._macro_tab.set_inspector_visible(True, emit=True)
        qt_app.processEvents()
        assert win._macro_tab.is_inspector_visible()
        assert win._config.inspector_visible is True

        # Persistência explícita em config.json isolado
        win._flush_config_to_disk()
        saved_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert saved_cfg["inspector_visible"] is True
    finally:
        win.shutdown(destroy_aux=True)
        qt_app.processEvents()

    # Nova instância restaura inspector_visible=True a partir do config.json
    win2 = MainWindow(enable_hooks=False)
    try:
        win2.show()
        qt_app.processEvents()
        assert win2._config.inspector_visible is True
        assert win2._macro_tab.is_inspector_visible() is True
    finally:
        win2.shutdown(destroy_aux=True)
        qt_app.processEvents()
