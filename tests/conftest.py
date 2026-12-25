"""Fixtures globais de limpeza Qt para evitar acúmulo O(N²) de widgets top-level."""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _cleanup_orphan_top_level_widgets() -> Iterator[None]:
    """Descarta janelas top-level remanescentes sem chamar close() ou app.quit()."""
    yield

    if "PySide6.QtWidgets" not in sys.modules:
        return

    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return

    for widget in list(app.topLevelWidgets()):
        if hasattr(widget, "_force_quit"):
            with contextlib.suppress(Exception):
                widget._force_quit = True
            shutdown = getattr(widget, "shutdown", None)
            if callable(shutdown):
                with contextlib.suppress(Exception):
                    shutdown()
        if hasattr(widget, "_allow_close"):
            with contextlib.suppress(Exception):
                widget._allow_close = True
        with contextlib.suppress(RuntimeError):
            widget.hide()
            widget.deleteLater()

    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
