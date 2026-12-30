"""Resolução segura, detecção de ciclos e reprodução sequencial de playlists de macros."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from macker.core.storage import load_macro
from macker.models import MacroDocument, MacroPlaylist, TargetWindowConfig
from macker.models.events import _is_unc_path
from macker.native.high_res_timer import wait_until

if TYPE_CHECKING:
    from macker.core.player import MacroPlayerService

logger = logging.getLogger(__name__)

MAX_CALL_DEPTH = 16
PlaylistState = Literal["idle", "running", "stopping"]
WaitFn = Callable[[float, threading.Event | None], bool]

_ALLOWED_MACRO_SUFFIXES: tuple[str, ...] = (".macker.json", ".macker", ".json")


def resolve_call_macro_path(
    raw_path: str,
    *,
    base_dir: Path | None = None,
    macros_dir: Path | None = None,
) -> Path:
    """Resolve e valida o caminho de uma macro encadeada (bloqueando UNC e extensões inválidas)."""
    if not isinstance(raw_path, str):
        raise ValueError("Caminho de macro inválido: esperado string.")
    cleaned = raw_path.strip()
    if not cleaned:
        raise ValueError("Caminho de macro não pode ser vazio.")
    if _is_unc_path(cleaned):
        raise ValueError(f"Caminho UNC não permitido para macro: {cleaned!r}")

    candidate = Path(cleaned)
    lower_name = candidate.name.lower()
    if not any(lower_name.endswith(suffix) for suffix in _ALLOWED_MACRO_SUFFIXES):
        raise ValueError(
            f"Extensão de macro não permitida ({candidate.name!r}); esperado .macker, .macker.json ou .json."
        )

    if candidate.is_absolute():
        return candidate.resolve()

    if base_dir is not None:
        from_base = (base_dir / candidate).resolve()
        if from_base.exists():
            return from_base

    if macros_dir is not None:
        from_macros = (macros_dir / candidate).resolve()
        if from_macros.exists():
            return from_macros

    if base_dir is not None:
        return (base_dir / candidate).resolve()
    if macros_dir is not None:
        return (macros_dir / candidate).resolve()
    return candidate.resolve()


def detect_macro_cycles(
    entry_path: Path,
    loader: Callable[[Path], MacroDocument] = load_macro,
    *,
    macros_dir: Path | None = None,
    max_depth: int = MAX_CALL_DEPTH,
) -> list[list[str]]:
    """Detecta ciclos diretos (A->A) e indiretos (A->B->C->A) via DFS com guarda de profundidade."""
    cycles: list[list[str]] = []
    seen_cycle_keys: set[tuple[str, ...]] = set()
    visited: set[Path] = set()
    visiting_stack: list[Path] = []
    visiting_index: dict[Path, int] = {}
    depth_limit = max(1, int(max_depth))

    def _dfs(current: Path) -> None:
        resolved = current.resolve()
        if resolved in visiting_index:
            start_idx = visiting_index[resolved]
            cycle = [str(p) for p in visiting_stack[start_idx:]] + [str(resolved)]
            key = tuple(cycle)
            if key not in seen_cycle_keys:
                seen_cycle_keys.add(key)
                cycles.append(cycle)
            return
        if resolved in visited:
            return
        if len(visiting_stack) >= depth_limit:
            return

        try:
            doc = loader(resolved)
        except Exception:
            visited.add(resolved)
            return

        visiting_index[resolved] = len(visiting_stack)
        visiting_stack.append(resolved)
        try:
            for call_action in doc.call_macro_actions:
                try:
                    next_path = resolve_call_macro_path(
                        call_action.macro_path,
                        base_dir=resolved.parent,
                        macros_dir=macros_dir,
                    )
                except ValueError:
                    continue
                _dfs(next_path)
        finally:
            visiting_stack.pop()
            visiting_index.pop(resolved, None)
            visited.add(resolved)

    _dfs(Path(entry_path))
    return cycles


class MacroPlaylistPlayer:
    """Executa etapas de uma MacroPlaylist em ordem sequencial ou em loop."""

    def __init__(
        self,
        player_service: MacroPlayerService,
        *,
        loader: Callable[[Path], MacroDocument] = load_macro,
        macros_dir: Path | None = None,
        wait_fn: WaitFn | None = None,
        on_step_changed: Callable[[int, str, str], None] | None = None,
        on_state_changed: Callable[[PlaylistState], None] | None = None,
    ) -> None:
        self._player = player_service
        self._loader = loader
        self._macros_dir = macros_dir
        self._wait_fn = wait_fn or (
            lambda target, stop_ev: wait_until(
                target, stop_event=stop_ev, spin_window_s=0.0
            )
        )
        self._on_step_changed = on_step_changed
        self._on_state_changed = on_state_changed

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id = 0
        self._state: PlaylistState = "idle"

    @property
    def state(self) -> PlaylistState:
        with self._lock:
            return self._state

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._state != "idle"

    def _emit_state(self, run_id: int, new_state: PlaylistState) -> None:
        with self._lock:
            if run_id != self._run_id or self._state == new_state:
                return
            self._state = new_state
        if self._on_state_changed is not None:
            self._on_state_changed(new_state)

    def _emit_step(self, step_index: int, step_state: str, error_msg: str = "") -> None:
        if self._on_step_changed is not None:
            self._on_step_changed(step_index, step_state, error_msg)

    def play(
        self,
        playlist: MacroPlaylist,
        *,
        target_window: TargetWindowConfig | None = None,
        base_dir: Path | None = None,
    ) -> bool:
        """Inicia a reprodução da playlist em thread daemon sem bloquear a UI."""
        if not playlist.steps:
            return False

        playlist_copy = MacroPlaylist.from_dict(playlist.to_dict())
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )

        with self._lock:
            if self._state != "idle":
                return False
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        thread = threading.Thread(
            target=self._run_worker,
            args=(run_id, stop_event, playlist_copy, target, base_dir),
            name=f"MackerPlaylistPlayer-{run_id}",
            daemon=True,
        )
        with self._lock:
            self._thread = thread
        thread.start()
        return True

    def play_blocking(
        self,
        playlist: MacroPlaylist,
        *,
        target_window: TargetWindowConfig | None = None,
        base_dir: Path | None = None,
    ) -> int:
        """Executa a playlist de forma síncrona e retorna o total de etapas concluídas."""
        if not playlist.steps:
            return 0

        playlist_copy = MacroPlaylist.from_dict(playlist.to_dict())
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )

        with self._lock:
            if self._state != "idle":
                return 0
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        return self._run_worker(run_id, stop_event, playlist_copy, target, base_dir)

    def stop(self, *, wait: bool = False) -> None:
        """Solicita parada imediata da playlist e do passo em execução."""
        notify_stopping = False
        with self._lock:
            self._stop_event.set()
            thread = self._thread
            if self._state == "running":
                self._state = "stopping"
                notify_stopping = True

        self._player.stop(wait=False)

        if notify_stopping and self._on_state_changed is not None:
            self._on_state_changed("stopping")

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def _run_worker(
        self,
        run_id: int,
        stop_event: threading.Event,
        playlist: MacroPlaylist,
        target_window: TargetWindowConfig,
        base_dir: Path | None,
    ) -> int:
        executed_steps = 0
        try:
            while not stop_event.is_set():
                any_executed_in_pass = False
                for idx, step in enumerate(playlist.steps):
                    if stop_event.is_set():
                        return executed_steps
                    if not step.enabled:
                        self._emit_step(idx, "skipped", "")
                        continue

                    try:
                        resolved_path = resolve_call_macro_path(
                            step.macro_path,
                            base_dir=base_dir,
                            macros_dir=self._macros_dir,
                        )
                        cycles = detect_macro_cycles(
                            resolved_path,
                            loader=self._loader,
                            macros_dir=self._macros_dir,
                            max_depth=MAX_CALL_DEPTH,
                        )
                        if cycles:
                            cycle_desc = " -> ".join(cycles[0])
                            raise ValueError(f"Ciclo de macros detectado: {cycle_desc}")
                        doc = self._loader(resolved_path)
                    except Exception as exc:
                        logger.warning(
                            "Erro ao preparar etapa %d da playlist (%s): %s",
                            idx,
                            step.macro_path,
                            exc,
                        )
                        self._emit_step(idx, "error", str(exc))
                        if playlist.stop_on_error:
                            return executed_steps
                        continue

                    if doc.is_empty:
                        self._emit_step(idx, "skipped", "")
                        continue

                    self._emit_step(idx, "running", "")
                    any_executed_in_pass = True
                    try:
                        self._player.play_blocking(
                            doc,
                            repeat=step.repeat,
                            speed=step.speed,
                            target_window=target_window,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Erro ao executar etapa %d da playlist (%s): %s",
                            idx,
                            step.macro_path,
                            exc,
                        )
                        self._emit_step(idx, "error", str(exc))
                        if playlist.stop_on_error:
                            return executed_steps
                        continue

                    if stop_event.is_set():
                        self._emit_step(idx, "stopped", "")
                        return executed_steps

                    executed_steps += 1
                    self._emit_step(idx, "completed", "")

                    if step.delay_after_ms > 0:
                        delay_target = time.perf_counter() + (step.delay_after_ms / 1000.0)
                        if not self._wait_fn(delay_target, stop_event):
                            return executed_steps

                if not playlist.loop or not any_executed_in_pass:
                    break
        finally:
            self._emit_state(run_id, "idle")
        return executed_steps
