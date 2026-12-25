"""Testes de regressão da Fase 2 (v3.4.1): CLI, Named Pipe IPC overlapped/SID, Foco Seguro e Hooks."""

from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from uuid import uuid4

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import macker.main as main_mod
import macker.native.win32_ipc as ipc_mod
import macker.native.win32_window as win_mod
from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.models import MacroDocument, TargetWindowConfig
from macker.native.win32_hooks import Win32HookManager
from macker.ui.main_window import MainWindow


def test_cli_parser_handles_missing_benchmark_output_value_skip_next_and_directories(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parsed = main_mod.parse_cli_args(["--benchmark-output", "--benchmark-startup"])
    assert parsed.benchmark_startup is True
    assert parsed.benchmark_output is None

    parsed_skip = main_mod.parse_cli_args(["-platform", "--restarting"])
    assert parsed_skip.restarting is True

    plain_dir = tmp_path / "macros"
    plain_dir.mkdir()
    macker_dir = tmp_path / "folder.macker"
    macker_dir.mkdir()
    parsed_dir1 = main_mod.parse_cli_args([str(plain_dir)])
    parsed_dir2 = main_mod.parse_cli_args([str(macker_dir)])
    assert parsed_dir1.macro_file is None
    assert parsed_dir2.macro_file is None

    rc = main_mod._run_startup_benchmark(
        main_mod.CliArgs(benchmark_startup=True, benchmark_output=tmp_path),
        time.perf_counter(),
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert captured.err.strip() != ""


def test_cli_relative_path_resolved_before_ipc_and_unc_preserved_for_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    resolve_fn = getattr(main_mod, "_resolve_cli_macro_path", None)
    assert callable(resolve_fn), "_resolve_cli_macro_path ausente em macker.main"

    sub = tmp_path / "sub"
    sub.mkdir()
    macro_file = save_macro_to_library(
        MacroDocument(name="RelMacro"),
        directory=sub,
        extension=".macker",
    )
    monkeypatch.chdir(tmp_path)
    rel = Path("sub") / macro_file.name
    assert resolve_fn(rel) == str(macro_file.resolve())

    unc_raw = r"\\server\share\evil.macker"
    assert resolve_fn(Path(unc_raw)) == unc_raw

    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    load_called: list[Path] = []
    orig_load = __import__("macker.ui.main_window", fromlist=["load_macro"]).load_macro
    monkeypatch.setattr(
        "macker.ui.main_window.load_macro",
        lambda p: (load_called.append(Path(p)), orig_load(p))[1],
    )

    win = MainWindow(enable_hooks=False)
    try:
        assert win.open_macro_from_external_path(Path(unc_raw)) is False
        assert load_called == []

        assert win.open_macro_from_external_path(rel) is True
        assert win._current_macro_path is not None
        assert win._current_macro_path.is_absolute()
        assert win._current_macro_path == macro_file.resolve()
        assert win._config.last_macro_path == str(macro_file.resolve())
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_ipc_pipe_name_includes_session_and_sddl_uses_user_sid_with_medium_il() -> None:
    pipe_name = ipc_mod.get_default_pipe_name()
    session_fn = getattr(ipc_mod, "_get_current_session_id", None)
    assert callable(session_fn)
    session_id = session_fn()
    assert f"_s{session_id}_" in pipe_name

    build_sddl = getattr(ipc_mod, "build_ipc_pipe_sddl", None)
    assert callable(build_sddl)
    sddl = build_sddl()
    assert ";;;IU" not in sddl
    assert "S:(ML;;NW;;;ME)" in sddl
    assert "S-1-5-" in sddl


def test_ipc_server_ignores_external_shutdown_and_survives_stalled_client_without_blocking() -> None:
    pipe_name = rf"\\.\pipe\MackerTestV341_{uuid4().hex}"
    received: list[tuple[str, str | None]] = []
    got_one = threading.Event()
    got_two = threading.Event()

    def _on_msg(action: str, path: str | None) -> None:
        received.append((action, path))
        if len(received) >= 1:
            got_one.set()
        if len(received) >= 2:
            got_two.set()

    server = ipc_mod.SingleInstanceIpcServer(
        on_message=_on_msg,
        pipe_name=pipe_name,
    )
    assert server.start() is True
    try:
        # 1) Payload __shutdown__ externo deve ser rejeitado e servidor continua vivo
        raw_shutdown = (json.dumps({"action": "__shutdown__", "path": None}) + "\n").encode("utf-8")
        assert ipc_mod._send_raw_payload(raw_shutdown, pipe_name, 500) is False
        assert server.is_running is True
        assert ipc_mod.send_ipc_command("activate", pipe_name=pipe_name, timeout_ms=800) is True
        assert got_one.wait(timeout=1.0) is True
        assert received == [("activate", None)]

        # 2) Cliente que abre o pipe mas não envia '\n' sofre timeout e não bloqueia próximo cliente
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        stalled = None
        deadline = time.perf_counter() + 0.5
        while time.perf_counter() < deadline:
            h = k32.CreateFileW(pipe_name, 0xC0000000, 0, None, 3, 0, None)
            if h not in (0, None, ctypes.c_void_p(-1).value):
                stalled = h
                break
            time.sleep(0.01)
        assert stalled is not None
        try:
            t0 = time.perf_counter()
            time.sleep(0.05)
            # Depois que o servidor der timeout no cliente travado (~500 ms), novo cliente conecta
            assert ipc_mod.send_ipc_command("activate", pipe_name=pipe_name, timeout_ms=1200) is True
            assert (time.perf_counter() - t0) < 1.5
        finally:
            k32.CloseHandle(stalled)
        assert got_two.wait(timeout=1.0) is True
        assert received == [("activate", None), ("activate", None)]
    finally:
        t_stop = time.perf_counter()
        server.stop()
        assert (time.perf_counter() - t_stop) < 0.5

    # 3) Ciclo stop() -> start() (UAC cancel) recria o handle FIRST_PIPE_INSTANCE sem erro
    assert server.start() is True
    try:
        assert ipc_mod.send_ipc_command("activate", pipe_name=pipe_name, timeout_ms=800) is True
    finally:
        server.stop()


def test_safe_focus_handles_hidden_hwnd_fallback_multilevel_owner_and_blocks_dual_visible_chrome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = TargetWindowConfig(
        mode="window",
        hwnd=100,
        process_name="chrome.exe",
        window_title="Docs",
    )

    # Cadeia multinível GW_OWNER: 300 -> 250 -> 100
    owners = {300: 250, 250: 100, 100: 0}
    fg_modal = win_mod.WindowInfo(hwnd=300, title="Salvar", process_name="chrome.exe", pid=1)
    assert (
        win_mod.matches_target_window(
            target,
            fg_modal,
            hwnd_exists_fn=lambda h: h == 100,
            hwnd_process_fn=lambda _h: "chrome.exe",
            owner_hwnd_fn=lambda h: owners.get(h, 0),
            hwnd_visible_fn=lambda _h: True,
        )
        is True
    )

    # Ciclo GW_OWNER: 10 -> 20 -> 10 deve encerrar sem loop infinito
    cycle_owners = {10: 20, 20: 10}
    fg_cycle = win_mod.WindowInfo(hwnd=10, title="Other", process_name="other.exe", pid=2)
    assert (
        win_mod.matches_target_window(
            target,
            fg_cycle,
            hwnd_exists_fn=lambda h: h == 100,
            hwnd_process_fn=lambda _h: "chrome.exe",
            owner_hwnd_fn=lambda h: cycle_owners.get(h, 0),
            hwnd_visible_fn=lambda _h: True,
        )
        is False
    )

    # 2 janelas visíveis do Chrome: NÃO deve fazer fallback por título enquanto target.hwnd estiver visível
    fg_chrome2 = win_mod.WindowInfo(hwnd=200, title="Docs", process_name="chrome.exe", pid=1)
    assert (
        win_mod.matches_target_window(
            target,
            fg_chrome2,
            hwnd_exists_fn=lambda h: h == 100,
            hwnd_process_fn=lambda _h: "chrome.exe",
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: True,
        )
        is False
    )

    # HWND oculto/cloaked após splash/reset DirectX: cai no fallback por (process_name, window_title)
    assert (
        win_mod.matches_target_window(
            target,
            fg_chrome2,
            hwnd_exists_fn=lambda h: h == 100,
            hwnd_process_fn=lambda _h: "chrome.exe",
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: False,
        )
        is True
    )

    # find_target_hwnd ignora target.hwnd oculto e retorna nova janela visível
    monkeypatch.setattr(win_mod, "is_window_valid", lambda h: h == 100)
    monkeypatch.setattr(win_mod, "get_process_name_for_hwnd", lambda _h: "chrome.exe")
    monkeypatch.setattr(win_mod.user32, "IsWindowVisible", lambda _h: 0)
    monkeypatch.setattr(win_mod, "is_window_cloaked", lambda _h: False)
    monkeypatch.setattr(
        win_mod,
        "list_visible_windows",
        lambda: [win_mod.WindowInfo(hwnd=200, title="Docs", process_name="chrome.exe", pid=1)],
    )
    assert win_mod.find_target_hwnd(target) == 200


def test_win32_hook_manager_reports_mouse_hook_failure_and_main_window_warns_on_start_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import macker.native.win32_hooks as wh

    errors: list[str] = []
    mgr = Win32HookManager(on_hook_error=errors.append)
    mgr._want_mouse_hook = True
    mgr._mouse_proc = object()
    monkeypatch.setattr(wh.user32, "SetWindowsHookExW", lambda *_a: 0)
    monkeypatch.setattr(wh.ctypes, "get_last_error", lambda: 5)
    mgr._sync_mouse_hook_on_thread()
    assert mgr.is_mouse_hook_installed is False
    assert "5" in mgr.last_error
    assert len(errors) == 1
    assert "WH_MOUSE_LL" in errors[0]

    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    monkeypatch.setattr(Win32HookManager, "start", lambda self: (setattr(self, "_last_error", "WH_KEYBOARD_LL error 5"), False)[1])
    win = MainWindow(enable_hooks=True)
    try:
        msg = win.statusBar().currentMessage()
        assert "WH_KEYBOARD_LL" in msg or "hook" in msg.lower()
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()
