"""Política compartilhada de segurança quando a janela alvo é minimizada ou fechada (5.5)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from macker.models import TargetWindowConfig
from macker.native.win32_window import TargetWindowStatus

TargetLostReason = Literal["minimized", "closed", "timeout", "alert"]
TargetLostCallback = Callable[[TargetWindowStatus, TargetLostReason], None]


@dataclass(frozen=True, slots=True)
class TargetLostTransition:
    """Resultado imutável da avaliação de estado da janela alvo."""

    should_pause: bool
    should_stop: bool
    alert_reason: TargetLostReason | None = None
    status: TargetWindowStatus = "any"


@dataclass
class TargetLostTracker:
    """Acompanha duração de perda do alvo e evita alertas repetidos por transição."""

    _lost_since: float | None = None
    _alerted: bool = False

    def reset(self) -> None:
        self._lost_since = None
        self._alerted = False

    def evaluate(
        self,
        status: TargetWindowStatus,
        target: TargetWindowConfig,
        now: float,
    ) -> TargetLostTransition:
        if status in ("any", "focused"):
            self.reset()
            return TargetLostTransition(
                should_pause=False,
                should_stop=False,
                alert_reason=None,
                status=status,
            )

        if status == "unfocused":
            # Apenas "minimized" e "closed" disparam a política de alvo perdido.
            self.reset()
            return TargetLostTransition(
                should_pause=True,
                should_stop=False,
                alert_reason=None,
                status=status,
            )

        # status in ("minimized", "closed")
        action = target.on_target_lost_action
        if action == "stop":
            return TargetLostTransition(
                should_pause=True,
                should_stop=True,
                alert_reason=status,
                status=status,
            )

        if action == "alert":
            alert_reason: TargetLostReason | None = None
            if not self._alerted:
                self._alerted = True
                alert_reason = status
            return TargetLostTransition(
                should_pause=True,
                should_stop=False,
                alert_reason=alert_reason,
                status=status,
            )

        # action == "pause"
        if self._lost_since is None:
            self._lost_since = now
        timeout_s = target.target_lost_timeout_s
        if timeout_s > 0 and (now - self._lost_since) >= timeout_s:
            return TargetLostTransition(
                should_pause=True,
                should_stop=True,
                alert_reason="timeout",
                status=status,
            )
        return TargetLostTransition(
            should_pause=True,
            should_stop=False,
            alert_reason=None,
            status=status,
        )


def evaluate_target_lost_transition(
    tracker: TargetLostTracker,
    status: TargetWindowStatus,
    target: TargetWindowConfig,
    now: float,
) -> TargetLostTransition:
    """Função pura utilitária que delega para ``tracker.evaluate``."""
    return tracker.evaluate(status, target, now)


__all__ = [
    "TargetLostCallback",
    "TargetLostReason",
    "TargetLostTracker",
    "TargetLostTransition",
    "evaluate_target_lost_transition",
]
