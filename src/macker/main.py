"""Ponto de entrada da aplicação Macker v2.0."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt

from macker.core.logging_setup import setup_logging
from macker.native.win32_types import enable_dpi_awareness
from macker.native.win32_window import set_app_user_model_id


def main() -> int:
    setup_logging()
    enable_dpi_awareness()
    set_app_user_model_id("Macker.App.2.0")

    from PySide6.QtWidgets import QApplication

    from macker.ui.main_window import MainWindow
    from macker.ui.theme import load_app_icon

    app = QApplication(sys.argv)
    app.setApplicationName("Macker")
    app.setOrganizationName("Macker")
    app.setStyle("Fusion")
    QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
    app.setWindowIcon(load_app_icon())

    window = MainWindow(enable_hooks=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
