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

from macker.ui.theme import ThemeName, get_tokens, normalize_theme


class OnboardingDialog(QDialog):
    """Assistente enxuto de 3 passos sem definir atalhos automaticamente."""

    _STEPS: tuple[tuple[str, str], ...] = (
        (
            "1. Gravar e Foco Seguro",
            "Use a aba Macro para gravar teclado e/ou mouse com filtros independentes.\n\n"
            "Selecione uma Janela Alvo no topo para ativar o Foco Seguro: se você trocar "
            "de janela (Alt+Tab), o Macker pausa e solta todas as teclas e botões automaticamente.",
        ),
        (
            "2. Definir Atalhos Globais",
            "Por segurança, nenhum atalho global vem preenchido por padrão.\n\n"
            "Acesse Configurações → Atalhos Globais para configurar combinações como "
            "Ctrl+F1 ou F6. O validador integrado avisa imediatamente sobre duplicatas e "
            "atalhos perigosos do sistema (como Alt+F4 ou Ctrl+Alt+Del).",
        ),
        (
            "3. Modo PiP & Parada de Emergência",
            "O botão PiP recolhe o Macker para uma mini janela sempre no topo enquanto "
            "você trabalha ou joga.\n\n"
            "Você também pode ativar 'Interromper ao mexer o mouse ou teclado' em "
            "Configurações e usar a Parada de Emergência a qualquer momento.",
        ),
    )

    def __init__(
        self,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._step_index = 0
        self.setWindowTitle("Guia rápido — Macker")
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setMaximumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel("Bem-vindo ao Macker")
        title.setObjectName("pageHeading")
        self._counter_lbl = QLabel("Passo 1 de 3")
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
        self._skip_btn = QPushButton("Pular")
        self._skip_btn.setObjectName("ghostBtn")
        self._skip_btn.clicked.connect(self.reject)

        self._prev_btn = QPushButton("Anterior")
        self._prev_btn.clicked.connect(self._go_prev)

        self._next_btn = QPushButton("Próximo")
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
        self._counter_lbl.setText(f"Passo {self._step_index + 1} de {total}")
        self._prev_btn.setEnabled(self._step_index > 0)
        self._next_btn.setText(
            "Concluir" if self._step_index == total - 1 else "Próximo"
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
