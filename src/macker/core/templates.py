"""Galeria embutida e 100% offline de templates práticos de macros (Starter Pack)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from macker.models import (
    CaptureFilters,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    SubLoopBlock,
    TimelineMarker,
    WaitAction,
)

# Virtual-Key / scan codes Windows usados nos templates (somente constantes puras).
_VK_TAB = 0x09
_VK_ENTER = 0x0D
_VK_SHIFT = 0x10
_VK_CTRL = 0x11
_VK_ALT = 0x12
_VK_SPACE = 0x20
_VK_C = 0x43
_VK_V = 0x56
_VK_W = 0x57
_VK_S = 0x53
_VK_ESC = 0x1B


@dataclass(frozen=True, slots=True)
class TemplateSpec:
    """Metadados e fábrica de um template offline de macro."""

    id: str
    title_key: str
    description_key: str
    category: str
    build_fn: Callable[[], MacroDocument]


def _build_double_click_burst() -> MacroDocument:
    return MacroDocument(
        name="Double Click Burst",
        tags=["template", "mouse"],
        capture_filters=CaptureFilters(
            record_keyboard=False,
            record_mouse_buttons=True,
            record_mouse_movement=False,
        ),
        notes=(
            "Rajada de cliques duplos no ponto (0, 0) como exemplo inicial.\n"
            "Ajuste o intervalo da pausa ou grave novamente sobre o alvo desejado."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Início", color="#3B82F6"),
            TimelineMarker(time_ms=220, label="Segundo clique", color="#10B981"),
        ],
        mouse_events=[
            MouseEvent(event_type="down", timestamp_ms=0, x=0, y=0, button="left"),
            MouseEvent(event_type="up", timestamp_ms=40, x=0, y=0, button="left"),
            MouseEvent(event_type="down", timestamp_ms=220, x=0, y=0, button="left"),
            MouseEvent(event_type="up", timestamp_ms=260, x=0, y=0, button="left"),
        ],
        wait_actions=[
            WaitAction(
                start_ms=45,
                duration_ms=170,
                jitter_ms=15,
                label="Intervalo entre cliques",
            ),
        ],
        sub_loops=[
            SubLoopBlock(start_ms=0, end_ms=300, repeats=3, label="Rajada 3x"),
        ],
    )


def _build_copy_paste_cycle() -> MacroDocument:
    return MacroDocument(
        name="Copy & Paste Cycle",
        tags=["template", "productivity"],
        notes=(
            "Executa Ctrl+C, aguarda um curto intervalo e envia Ctrl+V.\n"
            "Útil para transferir valores entre campos ou janelas já selecionadas."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Copiar (Ctrl+C)", color="#3B82F6"),
            TimelineMarker(time_ms=420, label="Colar (Ctrl+V)", color="#8B5CF6"),
        ],
        keyboard_actions=[
            KeyboardAction(
                vk_code=_VK_CTRL,
                scan_code=0x1D,
                key_name="Ctrl",
                start_ms=0,
                duration_ms=140,
            ),
            KeyboardAction(
                vk_code=_VK_C,
                scan_code=0x2E,
                key_name="C",
                start_ms=30,
                duration_ms=70,
            ),
            KeyboardAction(
                vk_code=_VK_CTRL,
                scan_code=0x1D,
                key_name="Ctrl",
                start_ms=420,
                duration_ms=140,
            ),
            KeyboardAction(
                vk_code=_VK_V,
                scan_code=0x2F,
                key_name="V",
                start_ms=450,
                duration_ms=70,
            ),
        ],
        wait_actions=[
            WaitAction(
                start_ms=150,
                duration_ms=260,
                jitter_ms=20,
                label="Aguardar área de transferência",
            ),
        ],
    )


def _build_form_tab_sequence() -> MacroDocument:
    return MacroDocument(
        name="Form Tab Sequence",
        tags=["template", "productivity"],
        notes=(
            "Navega por três campos com Tab e confirma com Enter.\n"
            "Insira ações de texto ou ajuste os tempos no inspetor lateral."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Campo 1", color="#3B82F6"),
            TimelineMarker(time_ms=260, label="Campo 2", color="#3B82F6"),
            TimelineMarker(time_ms=520, label="Campo 3", color="#3B82F6"),
            TimelineMarker(time_ms=800, label="Confirmar", color="#10B981"),
        ],
        keyboard_actions=[
            KeyboardAction(
                vk_code=_VK_TAB,
                scan_code=0x0F,
                key_name="Tab",
                start_ms=0,
                duration_ms=50,
            ),
            KeyboardAction(
                vk_code=_VK_TAB,
                scan_code=0x0F,
                key_name="Tab",
                start_ms=260,
                duration_ms=50,
            ),
            KeyboardAction(
                vk_code=_VK_TAB,
                scan_code=0x0F,
                key_name="Tab",
                start_ms=520,
                duration_ms=50,
            ),
            KeyboardAction(
                vk_code=_VK_ENTER,
                scan_code=0x1C,
                key_name="Enter",
                start_ms=800,
                duration_ms=60,
            ),
        ],
        wait_actions=[
            WaitAction(start_ms=60, duration_ms=190, label="Pausa campo 1"),
            WaitAction(start_ms=320, duration_ms=190, label="Pausa campo 2"),
            WaitAction(start_ms=580, duration_ms=210, label="Pausa pré-envio"),
        ],
    )


def _build_scroll_reader() -> MacroDocument:
    return MacroDocument(
        name="Scroll Reader",
        tags=["template", "mouse"],
        capture_filters=CaptureFilters(
            record_keyboard=False,
            record_mouse_buttons=True,
            record_mouse_movement=False,
        ),
        notes=(
            "Rola a página para baixo em passos suaves com pausas de leitura.\n"
            "Ajuste o sub-loop para aumentar ou reduzir a quantidade de rolagens."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Rolagem", color="#06B6D4"),
            TimelineMarker(time_ms=120, label="Leitura", color="#F59E0B"),
        ],
        mouse_events=[
            MouseEvent(
                event_type="wheel",
                timestamp_ms=0,
                x=0,
                y=0,
                wheel_delta=-120,
            ),
            MouseEvent(
                event_type="wheel",
                timestamp_ms=60,
                x=0,
                y=0,
                wheel_delta=-120,
            ),
        ],
        wait_actions=[
            WaitAction(
                start_ms=120,
                duration_ms=1200,
                jitter_ms=100,
                label="Tempo de leitura",
            ),
        ],
        sub_loops=[
            SubLoopBlock(start_ms=0, end_ms=1320, repeats=5, label="Ler 5 seções"),
        ],
    )


def _build_hold_and_release() -> MacroDocument:
    return MacroDocument(
        name="Hold & Release",
        tags=["template", "gaming"],
        notes=(
            "Mantém W pressionada para avançar, salta com Space e recua brevemente com S.\n"
            "Edite durações diretamente na timeline ou pelo inspetor lateral."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Avançar (W)", color="#10B981"),
            TimelineMarker(time_ms=600, label="Pular (Space)", color="#F59E0B"),
            TimelineMarker(time_ms=1350, label="Recuar (S)", color="#EF4444"),
        ],
        keyboard_actions=[
            KeyboardAction(
                vk_code=_VK_W,
                scan_code=0x11,
                key_name="W",
                start_ms=0,
                duration_ms=1000,
            ),
            KeyboardAction(
                vk_code=_VK_SPACE,
                scan_code=0x39,
                key_name="Space",
                start_ms=600,
                duration_ms=120,
            ),
            KeyboardAction(
                vk_code=_VK_S,
                scan_code=0x1F,
                key_name="S",
                start_ms=1350,
                duration_ms=400,
            ),
        ],
        wait_actions=[
            WaitAction(
                start_ms=1020,
                duration_ms=320,
                jitter_ms=25,
                label="Pausa de recuperação",
            ),
        ],
    )


def _build_timed_wait_loop() -> MacroDocument:
    return MacroDocument(
        name="Timed Wait Loop",
        tags=["template", "automation"],
        notes=(
            "Modelo minimalista combinando pausa explícita com jitter e sub-loop.\n"
            "Adicione teclas ou ações entre os marcadores conforme sua rotina."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Início do ciclo", color="#3B82F6"),
            TimelineMarker(time_ms=1100, label="Fim do ciclo", color="#10B981"),
        ],
        keyboard_actions=[
            KeyboardAction(
                vk_code=_VK_ENTER,
                scan_code=0x1C,
                key_name="Enter",
                start_ms=0,
                duration_ms=60,
            ),
        ],
        wait_actions=[
            WaitAction(
                start_ms=80,
                duration_ms=1000,
                jitter_ms=100,
                label="Espera cronometrada",
            ),
        ],
        sub_loops=[
            SubLoopBlock(start_ms=0, end_ms=1100, repeats=4, label="Repetir 4x"),
        ],
    )


def _build_hotkey_chord_starter() -> MacroDocument:
    return MacroDocument(
        name="Hotkey Chord Starter",
        tags=["template", "gaming"],
        notes=(
            "Demonstra um acorde simultâneo (Ctrl+Shift+Esc) e um atalho com Alt+Tab.\n"
            "Personalize as teclas ou utilize Ctrl+Shift+S para inserir novos acordes."
        ),
        markers=[
            TimelineMarker(time_ms=0, label="Acorde Ctrl+Shift+Esc", color="#8B5CF6"),
            TimelineMarker(time_ms=650, label="Alternar (Alt+Tab)", color="#06B6D4"),
        ],
        keyboard_actions=[
            KeyboardAction(
                vk_code=_VK_CTRL,
                scan_code=0x1D,
                key_name="Ctrl",
                start_ms=0,
                duration_ms=160,
            ),
            KeyboardAction(
                vk_code=_VK_SHIFT,
                scan_code=0x2A,
                key_name="Shift",
                start_ms=0,
                duration_ms=160,
            ),
            KeyboardAction(
                vk_code=_VK_ESC,
                scan_code=0x01,
                key_name="Esc",
                start_ms=25,
                duration_ms=90,
            ),
            KeyboardAction(
                vk_code=_VK_ALT,
                scan_code=0x38,
                key_name="Alt",
                start_ms=650,
                duration_ms=160,
            ),
            KeyboardAction(
                vk_code=_VK_TAB,
                scan_code=0x0F,
                key_name="Tab",
                start_ms=680,
                duration_ms=80,
            ),
        ],
        wait_actions=[
            WaitAction(
                start_ms=180,
                duration_ms=450,
                jitter_ms=30,
                label="Intervalo entre acordes",
            ),
        ],
    )


_TEMPLATES: tuple[TemplateSpec, ...] = (
    TemplateSpec(
        id="double_click_burst",
        title_key="template.double_click_burst.title",
        description_key="template.double_click_burst.desc",
        category="mouse",
        build_fn=_build_double_click_burst,
    ),
    TemplateSpec(
        id="copy_paste_cycle",
        title_key="template.copy_paste_cycle.title",
        description_key="template.copy_paste_cycle.desc",
        category="productivity",
        build_fn=_build_copy_paste_cycle,
    ),
    TemplateSpec(
        id="form_tab_sequence",
        title_key="template.form_tab_sequence.title",
        description_key="template.form_tab_sequence.desc",
        category="productivity",
        build_fn=_build_form_tab_sequence,
    ),
    TemplateSpec(
        id="scroll_reader",
        title_key="template.scroll_reader.title",
        description_key="template.scroll_reader.desc",
        category="mouse",
        build_fn=_build_scroll_reader,
    ),
    TemplateSpec(
        id="hold_and_release",
        title_key="template.hold_and_release.title",
        description_key="template.hold_and_release.desc",
        category="gaming",
        build_fn=_build_hold_and_release,
    ),
    TemplateSpec(
        id="timed_wait_loop",
        title_key="template.timed_wait_loop.title",
        description_key="template.timed_wait_loop.desc",
        category="automation",
        build_fn=_build_timed_wait_loop,
    ),
    TemplateSpec(
        id="hotkey_chord_starter",
        title_key="template.hotkey_chord_starter.title",
        description_key="template.hotkey_chord_starter.desc",
        category="gaming",
        build_fn=_build_hotkey_chord_starter,
    ),
)

_TEMPLATES_BY_ID: dict[str, TemplateSpec] = {spec.id: spec for spec in _TEMPLATES}


def list_templates() -> tuple[TemplateSpec, ...]:
    """Retorna todos os templates offline disponíveis em ordem estável."""
    return _TEMPLATES


def build_template_document(template_id: str) -> MacroDocument:
    """Instancia um novo MacroDocument a partir do ID de template informado."""
    spec = _TEMPLATES_BY_ID.get(template_id)
    if spec is None:
        raise KeyError(f"Template desconhecido: {template_id!r}")
    return spec.build_fn()


__all__ = [
    "TemplateSpec",
    "build_template_document",
    "list_templates",
]
