"""Testes da Fase 2 (v3.0.0): Win32 Named Pipe IPC, CLI, abertura externa e recuperação UAC."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.core.storage import load_config
from macker.main import parse_cli_args
from macker.models import KeyboardAction, MacroDocument
from macker.native.win32_ipc import (
    MAX_IPC_PAYLOAD_BYTES,
    SingleInstanceIpcServer,
    send_ipc_command,
)
from macker.native.win32_types import restart_as_admin
from macker.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_ipc_named_pipe_roundtrip_activate_and_open_file() -> None:
    pipe_name = rf"\\.\pipe\MackerTestPipe_{uuid4().hex}"
    received: list[tuple[str, str | None]] = []
    got_two = threading.Event()

    def _on_msg(action: str, file_path: str | None) -> None:
        received.append((action, file_path))
        if len(received) >= 2:
            got_two.set()

    server = SingleInstanceIpcServer(on_message=_on_msg, pipe_name=pipe_name)
    try:
        t0 = time.perf_counter()
        assert server.start() is True
        assert send_ipc_command("activate", pipe_name=pipe_name, timeout_ms=1000) is True
        assert (
            send_ipc_command(
                "open_file",
                r"C:\macros\Farm.macker",
                pipe_name=pipe_name,
                timeout_ms=1000,
            )
            is True
        )
        assert got_two.wait(timeout=1.0) is True
        assert (time.perf_counter() - t0) < 1.5
        assert received == [
            ("activate", None),
            ("open_file", r"C:\macros\Farm.macker"),
        ]

        # Payload acima do limite de 16 KB é rejeitado no cliente
        oversized = "A" * (MAX_IPC_PAYLOAD_BYTES + 128)
        assert (
            send_ipc_command("open_file", oversized, pipe_name=pipe_name, timeout_ms=500)
            is False
        )
        # JSON / ação inválida é rejeitada sem derrubar o servidor
        assert send_ipc_command("invalid_action", pipe_name=pipe_name, timeout_ms=500) is False
    finally:
        t_stop = time.perf_counter()
        server.stop()
        assert (time.perf_counter() - t_stop) < 1.0


def test_cli_parser_extracts_macro_file_and_restarting_flag(tmp_path: Path) -> None:
    f1 = tmp_path / "Farm.macker"
    f1.write_text('{"keyboard_actions": []}', encoding="utf-8")

    parsed = parse_cli_args(["--restarting", str(f1)])
    assert parsed.restarting is True
    assert parsed.macro_file == f1

    parsed_qt = parse_cli_args(["-platform", "offscreen", str(tmp_path / "a.macker.json")])
    assert parsed_qt.restarting is False
    assert parsed_qt.macro_file == tmp_path / "a.macker.json"

    parsed_empty = parse_cli_args([])
    assert parsed_empty.restarting is False
    assert parsed_empty.macro_file is None

    parsed_flags = parse_cli_args(["--restarting", "--unknown-flag"])
    assert parsed_flags.restarting is True
    assert parsed_flags.macro_file is None


def test_main_window_opens_initial_and_ipc_macro_respecting_busy_and_dirty_guards(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    doc_init = MacroDocument(
        name="InicialCLI",
        keyboard_actions=[
            KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
        ],
    )
    doc_ipc = MacroDocument(
        name="AbertaIPC",
        keyboard_actions=[
            KeyboardAction(id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=0, duration_ms=60)
        ],
    )
    p_init = save_macro_to_library(doc_init, directory=lib_dir, extension=".macker")
    p_ipc = save_macro_to_library(doc_ipc, directory=lib_dir, extension=".macker")

    bad_file = tmp_path / "corrupt.macker"
    bad_file.write_text("{corrompido", encoding="utf-8")

    win = MainWindow(enable_hooks=False, initial_macro_file=p_init)
    try:
        assert win._editor.document.name == "InicialCLI"
        assert win._current_macro_path == p_init

        # Se estiver em PiP, IPC sai do PiP e abre a macro solicitada
        win.enter_pip_mode("autoclicker")
        assert win._pip_active is True
        win._on_ipc_command("open_file", str(p_ipc))
        assert win._pip_active is False
        assert win._editor.document.name == "AbertaIPC"
        assert win._current_macro_path == p_ipc

        # Operação ativa impede troca de macro pelo IPC
        monkeypatch.setattr(win, "_is_any_operation_active", lambda: True)
        assert win.open_macro_from_external_path(p_init) is False
        assert win._editor.document.name == "AbertaIPC"
        monkeypatch.setattr(win, "_is_any_operation_active", lambda: False)

        # Dirty + usuário clica Não preserva edições
        win._editor.mark_dirty()
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
        assert win.open_macro_from_external_path(p_init) is False
        assert win._editor.document.name == "AbertaIPC"

        # Arquivo corrompido exibe aviso e não apaga macro atual
        warnings: list[str] = []
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: warnings.append(str(a[2] if len(a) > 2 else "")))
        assert win.open_macro_from_external_path(bad_file) is False
        assert len(warnings) == 1
        assert win._editor.document.name == "AbertaIPC"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_restart_as_admin_filters_old_file_args_and_recovers_on_uac_cancel(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import macker.native.win32_types as wt

    captured_params: list[str] = []
    monkeypatch.setattr(
        wt.shell32,
        "ShellExecuteW",
        lambda _h, _v, _e, params, _w, _s: (captured_params.append(params), 42)[1],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["macker.exe", "--restarting", r"C:\macros\Old.macker", r"C:\macros\Other.macker.json"],
    )
    assert restart_as_admin(extra_args=("--restarting",)) is True
    assert len(captured_params) == 1
    assert captured_params[0].count("--restarting") == 1
    assert "Old.macker" not in captured_params[0]
    assert "Other.macker.json" not in captured_params[0]

    # Recuperação após cancelamento do UAC em MainWindow
    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    events: list[str] = []
    win = MainWindow(
        enable_hooks=False,
        on_release_single_instance=lambda: events.append("release"),
        on_reacquire_single_instance=lambda: events.append("reacquire"),
    )
    try:
        win._enable_hooks = True
        monkeypatch.setattr(win._hook_manager, "start", lambda: (events.append("hooks_start"), True)[1])
        monkeypatch.setattr(win._hook_manager, "stop", lambda: events.append("hooks_stop"))
        monkeypatch.setattr(win._hotkeys, "reopen", lambda: events.append("hotkeys_reopen"))
        monkeypatch.setattr("macker.ui.main_window.restart_as_admin", lambda **_kw: False)

        win._on_restart_as_admin()
        assert "release" in events
        assert "reacquire" in events
        assert "hotkeys_reopen" in events
        assert "hooks_start" in events
        assert win._force_quit is False
    finally:
        win._enable_hooks = False
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
        _ = load_config(cfg_file)
