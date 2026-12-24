"""Testes de regressão da Fase 1 (Auditoria v2.3.1): ciclo de vida, modelos, persistência, biblioteca e observabilidade."""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import macker.core.sound_feedback as sound_feedback
from macker.core.library import (
    duplicate_library_macro,
    list_library_macros,
    load_macro_from_library,
    sanitize_macro_filename,
    save_macro_to_library,
)
from macker.core.logging_setup import setup_logging
from macker.core.storage import load_config, load_macro
from macker.models import (
    AppConfig,
    AutoClickerConfig,
    HotkeyBinding,
    HotkeyConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_single_instance_mutex_blocks_second_and_allows_restarting_handoff() -> None:
    from macker.main import SingleInstanceGuard

    mutex_name = f"Local\\MackerTestMutex_{uuid4().hex}"
    guard1 = SingleInstanceGuard(mutex_name=mutex_name)
    guard2 = SingleInstanceGuard(mutex_name=mutex_name)
    releaser: threading.Thread | None = None
    try:
        assert guard1.acquire() is True
        assert guard2.acquire(wait_timeout_s=0.05) is False

        def _release_soon() -> None:
            time.sleep(0.08)
            guard1.release()

        releaser = threading.Thread(target=_release_soon, daemon=True)
        releaser.start()
        assert guard2.acquire(wait_timeout_s=1.0) is True
    finally:
        if releaser is not None:
            releaser.join(timeout=1.0)
        guard2.release()
        guard1.release()


def test_app_does_not_quit_when_modal_closes_with_main_window_hidden(qt_app) -> None:
    from macker.main import configure_application

    prev = qt_app.quitOnLastWindowClosed()
    try:
        qt_app.setQuitOnLastWindowClosed(True)
        configure_application(qt_app)
        assert qt_app.quitOnLastWindowClosed() is False
    finally:
        qt_app.setQuitOnLastWindowClosed(prev)


def test_keyboard_action_and_mouse_event_validation_boundaries() -> None:
    # KeyboardAction invalid values
    for bad_kwargs in (
        {"vk_code": -1, "scan_code": 17, "key_name": "W", "start_ms": 0, "duration_ms": 50},
        {"vk_code": 99999, "scan_code": 17, "key_name": "W", "start_ms": 0, "duration_ms": 50},
        {"vk_code": True, "scan_code": 17, "key_name": "W", "start_ms": 0, "duration_ms": 50},
        {"vk_code": 0, "scan_code": 0, "key_name": "W", "start_ms": 0, "duration_ms": 50},
        {"vk_code": 0x57, "scan_code": 70000, "key_name": "W", "start_ms": 0, "duration_ms": 50},
        {"vk_code": 0x57, "scan_code": 17, "key_name": "W", "start_ms": -1, "duration_ms": 50},
        {"vk_code": 0x57, "scan_code": 17, "key_name": "W", "start_ms": 0, "duration_ms": 0},
        {"vk_code": 0x57, "scan_code": 17, "key_name": "", "start_ms": 0, "duration_ms": 50},
        {"vk_code": 0x57, "scan_code": 17, "key_name": "   ", "start_ms": 0, "duration_ms": 50},
    ):
        with pytest.raises(ValueError):
            KeyboardAction(**bad_kwargs)

    with pytest.raises(ValueError):
        KeyboardAction.from_dict({})
    with pytest.raises(ValueError):
        KeyboardAction.from_dict({"vk_code": None, "start_ms": 0, "duration_ms": 10})

    # MouseEvent invalid values & normalization
    for bad_ev in (
        {"event_type": "down", "timestamp_ms": 0, "x": 10, "y": 10, "button": 123},
        {"event_type": "down", "timestamp_ms": 0, "x": 10, "y": 10, "button": "x3"},
        {"event_type": "down", "timestamp_ms": 0, "x": 10, "y": 10, "button": None},
        {"event_type": "up", "timestamp_ms": 0, "x": 10, "y": 10, "button": None},
        {"event_type": "move", "timestamp_ms": -5, "x": 10, "y": 10},
        {"event_type": "move", "timestamp_ms": 0, "x": True, "y": 10},
    ):
        with pytest.raises(ValueError):
            MouseEvent(**bad_ev)

    ev_down = MouseEvent(event_type="down", timestamp_ms=10, x=5, y=5, button=" LEFT ")  # type: ignore[arg-type]
    assert ev_down.button == "left"
    ev_move = MouseEvent(event_type="move", timestamp_ms=10, x=5, y=5, button="left")
    assert ev_move.button is None
    ev_wheel = MouseEvent(event_type="wheel", timestamp_ms=0, x=0, y=0, wheel_delta=0, button="left")
    assert ev_wheel.button is None
    assert ev_wheel.describe() == "Scroll (0)"


def test_macro_document_rejects_nan_speed_preserves_explicit_infinite_false_and_deduplicates_ids() -> None:
    for bad_speed in (float("nan"), float("inf"), float("-inf"), True):
        with pytest.raises(ValueError):
            MacroDocument(playback_speed=bad_speed)  # type: ignore[arg-type]

    doc_explicit_false = MacroDocument(playback_repeat=0, infinite_repeat=False)
    assert doc_explicit_false.infinite_repeat is False
    assert doc_explicit_false.playback_repeat == 1

    doc_v1 = MacroDocument.from_dict({"playback_repeat": 0})
    assert doc_v1.infinite_repeat is True

    doc_null_filters = MacroDocument.from_dict(
        {"capture_filters": None, "keyboard_actions": None, "mouse_events": None}
    )
    assert doc_null_filters.is_empty is True

    with pytest.raises(ValueError):
        MacroDocument.from_dict({"capture_filters": "bad"})
    with pytest.raises(ValueError):
        MacroDocument.from_dict({"keyboard_actions": "bad"})

    dup_doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(id="dup-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=50),
            KeyboardAction(id="dup-1", vk_code=0x41, scan_code=30, key_name="A", start_ms=60, duration_ms=50),
        ],
        mouse_events=[
            MouseEvent(id="dup-1", event_type="move", timestamp_ms=10, x=1, y=2),
        ],
    )
    all_ids = [a.id for a in dup_doc.keyboard_actions] + [m.id for m in dup_doc.mouse_events]
    assert len(set(all_ids)) == 3


def test_models_config_decoupled_from_native_and_sanitizes_corrupt_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # AUD-14: format_label sem resolver não deve depender de macker.native
    monkeypatch.setitem(sys.modules, "macker.native.win32_types", None)
    assert HotkeyBinding(vk_code=0x70, ctrl=True).format_label() == "Ctrl+F1"

    # AUD-15: modificador redundante removido e vk inválido rejeitado
    b_mod = HotkeyBinding(vk_code=0xA2, ctrl=True, shift=True)
    assert b_mod.ctrl is False
    assert b_mod.shift is True
    for bad_vk in (True, 0, -1, 300):
        with pytest.raises(ValueError):
            HotkeyBinding(vk_code=bad_vk)  # type: ignore[arg-type]

    # AUD-16: tetos seguros e rejeição de bool
    assert AutoClickerConfig(hours=10**12).hours == 999
    assert AutoClickerConfig(fixed_x=10**9).fixed_x == 32767
    with pytest.raises(ValueError):
        AutoClickerConfig(hours=True)  # type: ignore[arg-type]

    # AUD-17: carga defensiva de config com subcampos null, preset corrupto/duplicado e hotkey duplicado
    cfg = AppConfig.from_dict(
        {
            "capture_filters": None,
            "autoclicker": None,
            "hotkeys": {
                "record_toggle": {"vk_code": 0x70, "ctrl": True},
                "play_toggle": {"vk_code": 0x70, "ctrl": True},
                "autoclicker_toggle": None,
                "emergency_stop": {"vk_code": 0},
            },
            "target_window": None,
            "countdown_s": None,
            "pip_opacity": None,
            "autoclicker_presets": [
                {"name": "Valido", "config": {"button": "left"}},
                {"name": "Corrupto", "config": {"button": "invalido"}},
                {"name": "valido", "config": {"button": "right"}},
            ],
        }
    )
    assert len(cfg.autoclicker_presets) == 1
    assert cfg.autoclicker_presets[0].name == "Valido"
    assert cfg.hotkeys.record_toggle == HotkeyBinding(vk_code=0x70, ctrl=True)
    assert cfg.hotkeys.play_toggle is None
    assert cfg.hotkeys.emergency_stop is None


def test_storage_utf8_bom_and_corrupt_config_creates_backup(tmp_path: Path) -> None:
    macro_path = tmp_path / "bom_macro.macker.json"
    macro_payload = json.dumps(
        {
            "version": "2.0",
            "name": "MacroBOM",
            "keyboard_actions": [],
            "mouse_events": [],
        }
    )
    macro_path.write_text("\ufeff" + macro_payload, encoding="utf-8")
    loaded_macro = load_macro(macro_path)
    assert loaded_macro.name == "MacroBOM"

    cfg_path = tmp_path / "config.json"
    cfg_payload = json.dumps({"theme": "nord", "countdown_s": 3})
    cfg_path.write_text("\ufeff" + cfg_payload, encoding="utf-8")
    loaded_cfg = load_config(cfg_path)
    assert loaded_cfg.theme == "nord"
    assert loaded_cfg.countdown_s == 3

    # Config corrompida (erro de tipo inesperado + JSON quebrado) cria .corrupt.bak
    cfg_path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    recovered = load_config(cfg_path)
    assert recovered.theme == "dark"
    bak_path = tmp_path / "config.json.corrupt.bak"
    assert bak_path.exists()
    assert bak_path.read_text(encoding="utf-8") == "[1, 2, 3]"


def test_library_no_write_probe_storm_reserved_names_filter_and_duplicate_name_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import macker.core.library as lib_mod
    from macker.core.library import clear_default_macros_dir_cache

    monkeypatch.setattr(lib_mod, "get_app_base_dir", lambda: tmp_path)
    clear_default_macros_dir_cache()

    probe_calls = 0
    real_is_writable = lib_mod._is_dir_writable

    def _counted_writable(folder: Path) -> bool:
        nonlocal probe_calls
        probe_calls += 1
        return real_is_writable(folder)

    monkeypatch.setattr(lib_mod, "_is_dir_writable", _counted_writable)

    for _ in range(5):
        list_library_macros()
    assert probe_calls == 1
    assert not list((tmp_path / "macros").glob(".macker_write_probe_*"))

    # AUD-37
    assert sanitize_macro_filename("CON") == "_CON"
    assert sanitize_macro_filename("LPT1.txt") == "_LPT1.txt"
    assert len(sanitize_macro_filename("a" * 300)) == 120
    assert sanitize_macro_filename('Farm: W/Space * "v1"') == "Farm_ W_Space _ _v1"
    assert sanitize_macro_filename("   ") == "Nova_Macro"

    # AUD-38
    lib_dir = tmp_path / "macros_filter"
    lib_dir.mkdir()
    (lib_dir / "notas.json").write_text('{"hello": "world"}', encoding="utf-8")
    (lib_dir / "Valida.json").write_text(
        '{"keyboard_actions": [], "mouse_events": []}', encoding="utf-8"
    )
    save_macro_to_library(MacroDocument(name="Valida"), directory=lib_dir)

    entries = list_library_macros(directory=lib_dir)
    assert [e.name for e in entries] == ["Valida", "Valida (json)"]

    # AUD-39
    doc = MacroDocument(name="Antigo")
    saved_path = save_macro_to_library(doc, name="NovoNome", directory=lib_dir)
    assert doc.name == "NovoNome"
    assert load_macro_from_library(saved_path).name == "NovoNome"

    raw_path = lib_dir / "JogarComidaClubex.macker.json"
    raw_path.write_text(
        json.dumps({"version": "2.0", "name": "Test", "keyboard_actions": [], "mouse_events": []}),
        encoding="utf-8",
    )
    dup_path = duplicate_library_macro(raw_path)
    assert dup_path.name == "JogarComidaClubex (Cópia).macker.json"
    assert load_macro_from_library(dup_path).name == "JogarComidaClubex (Cópia)"


def test_legacy_macros_not_resurrected_after_delete_or_rename(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from macker.ui.main_window import MainWindow

    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    legacy_dir.mkdir()
    save_macro_to_library(MacroDocument(name="Clubex"), directory=legacy_dir)

    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win1 = MainWindow(enable_hooks=False)
    try:
        assert (lib_dir / "Clubex.macker.json").exists()
        assert win1._config.legacy_macros_migrated is True
    finally:
        win1.shutdown()
        win1.close()

    (lib_dir / "Clubex.macker.json").unlink()

    win2 = MainWindow(enable_hooks=False)
    try:
        assert not (lib_dir / "Clubex.macker.json").exists()
    finally:
        win2.shutdown()
        win2.close()


def test_logging_captures_worker_thread_exception(tmp_path: Path) -> None:
    log_file = tmp_path / "macker.log"
    logger = logging.getLogger("macker")
    old_handlers = list(logger.handlers)
    old_sys_hook = sys.excepthook
    old_thr_hook = threading.excepthook
    try:
        for h in old_handlers:
            logger.removeHandler(h)
        setup_logging(log_file)

        def _boom() -> None:
            raise RuntimeError("falha simulada no worker")

        t = threading.Thread(target=_boom, name="WorkerCrashTest")
        t.start()
        t.join(timeout=2.0)

        for h in logger.handlers:
            h.flush()
        content = log_file.read_text(encoding="utf-8")
        assert "Exceção não tratada na thread" in content
        assert "falha simulada no worker" in content
    finally:
        for h in list(logger.handlers):
            logger.removeHandler(h)
            h.close()
        for h in old_handlers:
            logger.addHandler(h)
        sys.excepthook = old_sys_hook
        threading.excepthook = old_thr_hook


def test_sound_feedback_uses_single_bounded_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    started_gate = threading.Event()
    release_gate = threading.Event()
    played: list[tuple[int, int]] = []

    def _fake_emit(freq: int, duration_ms: int) -> None:
        played.append((freq, duration_ms))
        started_gate.set()
        release_gate.wait(timeout=1.0)

    monkeypatch.setattr(sound_feedback, "_emit_beep", _fake_emit)

    before_threads = {t.ident for t in threading.enumerate() if "SoundFeedback" in t.name}
    for _ in range(10):
        sound_feedback.play_feedback_tone("pause_focus", enabled=True)

    assert started_gate.wait(timeout=1.0)
    worker_threads = [t for t in threading.enumerate() if "SoundFeedback" in t.name]
    assert len(worker_threads) == 1
    assert sound_feedback._sound_queue.qsize() <= 2

    release_gate.set()
    deadline = time.perf_counter() + 1.0
    while sound_feedback._sound_queue.qsize() > 0 and time.perf_counter() < deadline:
        time.sleep(0.01)
    assert len(played) <= 3
    assert before_threads or True
