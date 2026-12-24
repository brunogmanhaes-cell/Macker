"""Ponto de entrada da aplicação Macker v2.3.1."""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt

from macker.core.logging_setup import setup_logging
from macker.native.win32_types import enable_dpi_awareness, kernel32, user32
from macker.native.win32_window import set_app_user_model_id

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

_ERROR_ALREADY_EXISTS = 183
_ERROR_ACCESS_DENIED = 5

kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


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
    from PySide6.QtWidgets import QApplication

    from macker.ui.theme import load_app_icon

    app.setApplicationName("Macker")
    app.setOrganizationName("Macker")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
    app.setWindowIcon(load_app_icon())


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    is_restarting = "--restarting" in args

    guard = SingleInstanceGuard()
    if not guard.acquire(wait_timeout_s=3.0 if is_restarting else 0.0):
        user32.MessageBoxW(
            None,
            "O Macker já está em execução.",
            "Macker",
            0x40,
        )
        return 0

    try:
        setup_logging()
        enable_dpi_awareness()
        set_app_user_model_id("Macker.App")

        from PySide6.QtWidgets import QApplication

        from macker.ui.main_window import MainWindow

        app = QApplication(sys.argv)
        configure_application(app)

        window = MainWindow(
            enable_hooks=True,
            on_release_single_instance=guard.release,
        )
        window.show()
        return app.exec()
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
