"""Ponto de entrada da aplicação Macker v3.0.0."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from macker.core.app_paths import is_frozen_app
from macker.core.logging_setup import setup_logging
from macker.native.win32_ipc import (
    SingleInstanceIpcServer,
    send_ipc_command,
    send_ipc_request,
)
from macker.native.win32_types import enable_dpi_awareness, kernel32, user32
from macker.native.win32_window import set_app_user_model_id

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

_ERROR_ALREADY_EXISTS = 183
_ERROR_ACCESS_DENIED = 5
_QT_FLAGS_WITH_VALUE = frozenset(
    {
        "-platform",
        "-platformpluginpath",
        "-platformtheme",
        "-plugin",
        "-display",
        "-geometry",
        "-style",
        "-stylesheet",
        "-widgetcount",
        "-qwindowtitle",
        "-qwindowicon",
        "-qwindowgeometry",
    }
)
_MACRO_SUFFIXES = (".macker", ".macker.json", ".json")
_VALID_CLICKER_COMMANDS = frozenset({"start", "stop", "toggle"})

kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


@dataclass(frozen=True, slots=True)
class CliArgs:
    """Argumentos de linha de comando suportados pelo Macker."""

    restarting: bool = False
    macro_file: Path | None = None
    benchmark_startup: bool = False
    benchmark_output: Path | None = None
    minimized: bool = False
    play_macro: Path | None = None
    stop_all: bool = False
    profile_id: str | None = None
    clicker_command: str | None = None
    headless: bool = False


def _is_unc_path_str(raw: str) -> bool:
    return raw.startswith(("\\\\", "//")) or raw.lower().startswith("\\\\?\\unc\\")


def _resolve_cli_macro_path(path: Path) -> str:
    raw = str(path)
    if _is_unc_path_str(raw):
        return raw
    try:
        return str(path.resolve())
    except OSError:
        return os.path.abspath(raw)


def parse_cli_args(argv: list[str]) -> CliArgs:
    """Interpreta flags conhecidas e captura o primeiro arquivo de macro posicional."""
    restarting = False
    benchmark_startup = False
    benchmark_output: Path | None = None
    macro_file: Path | None = None
    minimized = False
    play_macro: Path | None = None
    stop_all = False
    profile_id: str | None = None
    clicker_command: str | None = None
    headless = False
    expect_value: str | None = None
    skip_next = False

    for raw in argv:
        arg = raw.strip()
        if expect_value is not None:
            field_name = expect_value
            expect_value = None
            if arg and not arg.startswith("-"):
                if field_name == "benchmark_output":
                    benchmark_output = Path(arg)
                elif field_name == "play":
                    play_macro = Path(arg)
                elif field_name == "profile":
                    profile_id = arg
                elif field_name == "clicker":
                    low = arg.lower()
                    if low in _VALID_CLICKER_COMMANDS:
                        clicker_command = low
                continue
        if skip_next:
            skip_next = False
            if not arg.startswith("--"):
                continue
        if not arg:
            continue
        if arg == "--restarting":
            restarting = True
            continue
        if arg == "--minimized":
            minimized = True
            continue
        if arg == "--headless":
            headless = True
            continue
        if arg == "--stop":
            stop_all = True
            continue
        if arg == "--benchmark-startup":
            benchmark_startup = True
            continue
        if arg == "--benchmark-output":
            expect_value = "benchmark_output"
            continue
        if arg.startswith("--benchmark-output="):
            val = arg.split("=", 1)[1].strip()
            if val:
                benchmark_output = Path(val)
            continue
        if arg == "--play":
            expect_value = "play"
            continue
        if arg.startswith("--play="):
            val = arg.split("=", 1)[1].strip()
            if val:
                play_macro = Path(val)
            continue
        if arg == "--profile":
            expect_value = "profile"
            continue
        if arg.startswith("--profile="):
            val = arg.split("=", 1)[1].strip()
            if val:
                profile_id = val
            continue
        if arg == "--clicker":
            expect_value = "clicker"
            continue
        if arg.startswith("--clicker="):
            val = arg.split("=", 1)[1].strip().lower()
            if val in _VALID_CLICKER_COMMANDS:
                clicker_command = val
            continue
        if arg in _QT_FLAGS_WITH_VALUE:
            skip_next = True
            continue
        if arg.startswith("-"):
            continue
        if macro_file is None:
            candidate = Path(arg)
            lname = candidate.name.lower()
            if candidate.is_file() or (
                not candidate.is_dir() and any(lname.endswith(ext) for ext in _MACRO_SUFFIXES)
            ):
                macro_file = candidate

    return CliArgs(
        restarting=restarting,
        macro_file=macro_file,
        benchmark_startup=benchmark_startup,
        benchmark_output=benchmark_output,
        minimized=minimized,
        play_macro=play_macro,
        stop_all=stop_all,
        profile_id=profile_id,
        clicker_command=clicker_command,
        headless=headless,
    )


class SingleInstanceGuard:
    """Garante instância única do Macker usando Named Mutex Win32."""

    def __init__(self, mutex_name: str = "Local\\MackerSingleInstanceMutex") -> None:
        self._mutex_name = mutex_name
        self._handle: int | None = None

    @property
    def is_acquired(self) -> bool:
        return self._handle is not None

    def acquire(
        self,
        *,
        wait_timeout_s: float = 0.0,
        poll_interval_s: float = 0.05,
    ) -> bool:
        if self._handle is not None:
            return True

        deadline = time.perf_counter() + max(0.0, float(wait_timeout_s))
        step = max(0.01, float(poll_interval_s))
        while True:
            ctypes.set_last_error(0)
            handle = kernel32.CreateMutexW(None, False, self._mutex_name)
            last_err = ctypes.get_last_error()

            if handle:
                if last_err != _ERROR_ALREADY_EXISTS:
                    self._handle = int(handle)
                    return True
                # Sempre fecha o handle duplicado para não manter o mutex vivo
                kernel32.CloseHandle(handle)
            elif last_err != _ERROR_ACCESS_DENIED:
                # Falha inesperada de criação de mutex não deve impedir uso
                return True

            if time.perf_counter() >= deadline:
                return False
            time.sleep(step)

    def release(self) -> None:
        if self._handle is not None:
            kernel32.CloseHandle(wintypes.HANDLE(self._handle))
            self._handle = None


def configure_application(app: QApplication) -> None:
    """Configura propriedades globais obrigatórias do QApplication."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from macker.ui.theme import load_app_icon

    app.setApplicationName("Macker")
    app.setOrganizationName("Macker")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
    app.setWindowIcon(load_app_icon())


def _run_startup_benchmark(cli: CliArgs, t0: float) -> int:
    """Inicia a MainWindow sem hooks/mutex/IPC, mede startup_ms e encerra sem deadlock."""
    import json

    if cli.benchmark_output is not None and cli.benchmark_output.exists() and cli.benchmark_output.is_dir():
        print(
            f"Erro: --benchmark-output aponta para um diretório: {cli.benchmark_output}",
            file=sys.stderr,
        )
        return 2

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from macker import __version__
    from macker.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    configure_application(app)
    window = MainWindow(enable_hooks=False)
    window.show()

    def _finish() -> None:
        startup_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        payload = {
            "startup_ms": startup_ms,
            "version": __version__,
            "frozen": is_frozen_app(),
            "platform": sys.platform,
            "qpa_platform": app.platformName(),
        }
        encoded = json.dumps(payload, indent=2)
        if cli.benchmark_output is not None:
            out_path = cli.benchmark_output
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = out_path.with_suffix(f"{out_path.suffix}.{os.getpid()}.tmp")
            tmp.write_text(encoded, encoding="utf-8")
            tmp.replace(out_path)
        try:
            print(encoded, flush=True)
        except OSError:
            pass
        window._force_quit = True
        window.shutdown()
        window.close()
        app.quit()

    QTimer.singleShot(0, _finish)
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    t0 = time.perf_counter()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    cli = parse_cli_args(raw_args)

    if cli.benchmark_startup:
        enable_dpi_awareness()
        set_app_user_model_id("Macker.App")
        return _run_startup_benchmark(cli, t0)

    guard = SingleInstanceGuard()
    resolved_macro_str = (
        _resolve_cli_macro_path(cli.macro_file) if cli.macro_file is not None else None
    )
    resolved_play_str = (
        _resolve_cli_macro_path(cli.play_macro) if cli.play_macro is not None else None
    )
    has_ipc_control_flags = (
        cli.stop_all
        or cli.profile_id is not None
        or cli.clicker_command is not None
        or resolved_play_str is not None
    )
    if not guard.acquire(wait_timeout_s=3.0 if cli.restarting else 0.0):
        if has_ipc_control_flags:
            all_ok = True
            if cli.stop_all:
                resp = send_ipc_request({"action": "stop_all"})
                all_ok = bool(resp and resp.get("ok")) and all_ok
            if cli.profile_id is not None:
                resp = send_ipc_request(
                    {"action": "switch_profile", "profile_id": cli.profile_id}
                )
                all_ok = bool(resp and resp.get("ok")) and all_ok
            if cli.clicker_command is not None:
                resp = send_ipc_request(
                    {"action": "clicker_control", "command": cli.clicker_command}
                )
                all_ok = bool(resp and resp.get("ok")) and all_ok
            if resolved_play_str is not None:
                resp = send_ipc_request(
                    {"action": "play_macro", "path": resolved_play_str}
                )
                all_ok = bool(resp and resp.get("ok")) and all_ok
            return 0 if all_ok else 2

        action = "open_file" if resolved_macro_str is not None else "activate"
        target = resolved_macro_str
        if send_ipc_command(action, target):
            return 0
        user32.MessageBoxW(
            None,
            "O Macker já está em execução.",
            "Macker",
            0x40,
        )
        return 0

    if (
        cli.stop_all
        and cli.profile_id is None
        and cli.clicker_command is None
        and resolved_play_str is None
        and resolved_macro_str is None
    ):
        guard.release()
        return 0

    ipc_server: SingleInstanceIpcServer | None = None
    try:
        setup_logging()
        enable_dpi_awareness()
        set_app_user_model_id("Macker.App")

        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from macker.ui.main_window import MainWindow

        app = QApplication(sys.argv)
        configure_application(app)

        window_holder: list[MainWindow] = []

        def _on_ipc_message(action: str, file_path: str | None) -> None:
            if window_holder:
                window_holder[0]._bridge.ipc_command_requested.emit(
                    action, file_path or ""
                )

        def _on_ipc_request(payload: dict[str, object]) -> dict[str, object]:
            if window_holder:
                return window_holder[0].handle_ipc_request(payload)
            return {"ok": False, "error": "starting"}

        ipc_server = SingleInstanceIpcServer(
            on_message=_on_ipc_message,
            on_request=_on_ipc_request,
        )
        ipc_server.start()

        def _release_single_instance() -> None:
            if ipc_server is not None:
                ipc_server.stop()
            guard.release()

        def _reacquire_single_instance() -> None:
            guard.acquire(wait_timeout_s=0.0)
            if ipc_server is not None:
                ipc_server.start()

        window = MainWindow(
            enable_hooks=True,
            initial_macro_file=Path(resolved_macro_str) if resolved_macro_str is not None else None,
            is_restarting=cli.restarting,
            on_release_single_instance=_release_single_instance,
            on_reacquire_single_instance=_reacquire_single_instance,
            start_minimized=cli.minimized,
            headless=cli.headless,
        )
        window_holder.append(window)
        if not cli.minimized and not cli.headless:
            window.show()

        if (
            cli.profile_id is not None
            or cli.clicker_command is not None
            or resolved_play_str is not None
        ):
            def _run_initial_cli_actions() -> None:
                if cli.profile_id is not None:
                    window.handle_ipc_request(
                        {"action": "switch_profile", "profile_id": cli.profile_id}
                    )
                if cli.clicker_command is not None:
                    window.handle_ipc_request(
                        {"action": "clicker_control", "command": cli.clicker_command}
                    )
                if resolved_play_str is not None:
                    window.handle_ipc_request(
                        {"action": "play_macro", "path": resolved_play_str}
                    )

            QTimer.singleShot(0, _run_initial_cli_actions)

        return app.exec()
    finally:
        if ipc_server is not None:
            ipc_server.stop()
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
