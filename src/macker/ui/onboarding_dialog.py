"""Guia rápido de 3 passos exibido na primeira abertura interativa do Macker."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from macker.core.i18n import tr
from macker.ui.theme import ThemeName, get_tokens, normalize_theme


class OnboardingDialog(QDialog):
    """Assistente enxuto de 3 passos sem definir atalhos automaticamente."""

    def __init__(
        self,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._step_index = 0
        self._STEPS: tuple[tuple[str, str], ...] = (
            (tr("onboarding.step1_title"), tr("onboarding.step1_body")),
            (tr("onboarding.step2_title"), tr("onboarding.step2_body")),
            (tr("onboarding.step3_title"), tr("onboarding.step3_body")),
        )
        self.setWindowTitle(tr("onboarding.title"))
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setMaximumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel(tr("onboarding.welcome"))
        title.setObjectName("pageHeading")
        self._counter_lbl = QLabel(
            tr("onboarding.counter", step=1, total=len(self._STEPS))
        )
        self._counter_lbl.setObjectName("mutedLabel")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._counter_lbl)
        root.addLayout(header)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 16, 16, 16)

        self._stack = QStackedWidget()
        for step_title, body_text in self._STEPS:
            page = QWidget()
            p_lay = QVBoxLayout(page)
            p_lay.setContentsMargins(0, 0, 0, 0)
            p_lay.setSpacing(10)

            s_title = QLabel(step_title)
            s_title.setStyleSheet("font-size: 15px; font-weight: 700;")
            s_body = QLabel(body_text)
            s_body.setWordWrap(True)
            s_body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            s_body.setStyleSheet(
                f"color: {get_tokens(self._theme)['text_muted']}; font-size: 13px; line-height: 1.4;"
            )
            p_lay.addWidget(s_title)
            p_lay.addWidget(s_body)
            p_lay.addStretch(1)
            self._stack.addWidget(page)

        card_layout.addWidget(self._stack)
        root.addWidget(card, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._skip_btn = QPushButton(tr("onboarding.skip"))
        self._skip_btn.setObjectName("ghostBtn")
        self._skip_btn.clicked.connect(self.reject)

        self._prev_btn = QPushButton(tr("onboarding.prev"))
        self._prev_btn.clicked.connect(self._go_prev)

        self._next_btn = QPushButton(tr("onboarding.next"))
        self._next_btn.setObjectName("playBtn")
        self._next_btn.setProperty("state", "idle")
        self._next_btn.clicked.connect(self._go_next)

        footer.addWidget(self._skip_btn)
        footer.addStretch(1)
        footer.addWidget(self._prev_btn)
        footer.addWidget(self._next_btn)
        root.addLayout(footer)

        self._sync_step_ui()

    @property
    def current_step(self) -> int:
        return self._step_index

    def _sync_step_ui(self) -> None:
        total = len(self._STEPS)
        self._stack.setCurrentIndex(self._step_index)
        self._counter_lbl.setText(
            tr("onboarding.counter", step=self._step_index + 1, total=total)
        )
        self._prev_btn.setEnabled(self._step_index > 0)
        self._next_btn.setText(
            tr("onboarding.finish")
            if self._step_index == total - 1
            else tr("onboarding.next")
        )

    def _go_prev(self) -> None:
        if self._step_index > 0:
            self._step_index -= 1
            self._sync_step_ui()

    def _go_next(self) -> None:
        if self._step_index < len(self._STEPS) - 1:
            self._step_index += 1
            self._sync_step_ui()
        else:
            self.accept()
