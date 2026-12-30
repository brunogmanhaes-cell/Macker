"""Monitoramento automático de janela em foco para auto-ativação de perfis."""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

from macker.models import DEFAULT_PROFILE_ID, AppProfile
from macker.native.win32_window import (
    ForegroundWinEventHook,
    WindowInfo,
    get_foreground_window_info,
    matches_target_window,
)

logger = logging.getLogger(__name__)

_MIN_DEBOUNCE_MS = 250
_MIN_POLL_INTERVAL_MS = 150
_MAX_POLL_INTERVAL_MS = 5000


class ProfileWatcherService:
    """Detecta mudanças de janela em foco e ativa perfis correspondentes com debounce."""

    def __init__(
        self,
        *,
        profiles_provider: Callable[[], Sequence[AppProfile]],
        active_profile_provider: Callable[[], str],
        can_switch_fn: Callable[[], bool],
        on_profile_match: Callable[[str], None],
        hook_factory: Callable[[Callable[[int], None]], Any] | None = ForegroundWinEventHook,
        fg_info_fn: Callable[[], WindowInfo | None] = get_foreground_window_info,
        clock: Callable[[], float] = time.monotonic,
        poll_interval_ms: int = 500,
        debounce_ms: int = 250,
    ) -> None:
        self._profiles_provider = profiles_provider
        self._active_profile_provider = active_profile_provider
        self._can_switch_fn = can_switch_fn
        self._on_profile_match = on_profile_match
        self._hook_factory = hook_factory
        self._fg_info_fn = fg_info_fn
        self._clock = clock
        self._poll_interval_ms = max(
            _MIN_POLL_INTERVAL_MS, min(_MAX_POLL_INTERVAL_MS, int(poll_interval_ms))
        )
        self._debounce_ms = max(_MIN_DEBOUNCE_MS, int(debounce_ms))

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._running = False
        self._using_poll_fallback = False
        self._hook: Any = None
        self._thread: threading.Thread | None = None

        self._candidate_id: str | None = None
        self._candidate_since: float | None = None
        self._last_emitted_id: str | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def using_poll_fallback(self) -> bool:
        with self._lock:
            return self._using_poll_fallback

    def set_poll_interval_ms(self, ms: int) -> None:
        """Atualiza o intervalo do polling fallback (150..5000 ms)."""
        clamped = max(_MIN_POLL_INTERVAL_MS, min(_MAX_POLL_INTERVAL_MS, int(ms)))
        with self._lock:
            self._poll_interval_ms = clamped
        self._wake_event.set()

    def _reset_candidate(self) -> None:
        with self._lock:
            self._candidate_id = None
            self._candidate_since = None
            self._last_emitted_id = None

    @staticmethod
    def _find_best_match(
        profiles: Sequence[AppProfile], fg: WindowInfo | None
    ) -> str | None:
        if fg is None:
            return None

        best_id: str | None = None
        best_rank: tuple[int, int] = (0, -1)

        for profile in profiles:
            pid = str(profile.id or "").strip()
            if not pid or pid.lower() == DEFAULT_PROFILE_ID:
                continue
            tw = profile.target_window
            if not tw.is_window_targeted:
                continue
            if not matches_target_window(tw, fg):
                continue

            has_proc = bool(tw.process_name.strip())
            has_title = bool(tw.window_title.strip())
            score = 2 if (has_proc and has_title) else 1
            rank = (score, 1 if has_proc else 0)
            if rank > best_rank:
                best_rank = rank
                best_id = pid

        return best_id

    def evaluate_now(self) -> str | None:
        """Avalia a janela em foco atual com anti-flap debounce e guarda can_switch_fn."""
        try:
            can_switch = bool(self._can_switch_fn())
        except Exception:
            logger.exception("Erro ao consultar can_switch_fn no ProfileWatcherService")
            can_switch = False

        if not can_switch:
            self._reset_candidate()
            return None

        try:
            fg = self._fg_info_fn()
            profiles = self._profiles_provider()
            active_id = str(self._active_profile_provider() or "").strip()
        except Exception:
            logger.exception("Erro ao consultar estado no ProfileWatcherService")
            return None

        matched_id = self._find_best_match(profiles, fg)
        now = float(self._clock())
        debounce_s = self._debounce_ms / 1000.0
        to_emit: str | None = None

        with self._lock:
            if matched_id is None:
                self._candidate_id = None
                self._candidate_since = None
                self._last_emitted_id = None
                return None

            if matched_id.lower() == active_id.lower():
                self._candidate_id = matched_id
                self._candidate_since = now
                self._last_emitted_id = matched_id
                return None

            if matched_id != self._candidate_id:
                self._candidate_id = matched_id
                self._candidate_since = now
                return None

            if self._candidate_since is None:
                self._candidate_since = now
                return None

            if (now - self._candidate_since) < debounce_s:
                return None

            if self._last_emitted_id == matched_id:
                return None

            self._last_emitted_id = matched_id
            to_emit = matched_id

        if to_emit is not None:
            try:
                self._on_profile_match(to_emit)
            except Exception:
                logger.exception(
                    "Erro no callback on_profile_match do ProfileWatcherService"
                )
        return to_emit

    def _on_hook_event(self, _hwnd: int) -> None:
        self._wake_event.set()

    def _remaining_debounce_s(self) -> float | None:
        with self._lock:
            if (
                self._candidate_id is None
                or self._candidate_since is None
                or self._last_emitted_id == self._candidate_id
            ):
                return None
            elapsed = float(self._clock()) - self._candidate_since
            remaining = (self._debounce_ms / 1000.0) - elapsed
            return max(0.01, remaining)

    def start(self) -> bool:
        """Inicia monitoramento via ForegroundWinEventHook ou polling fallback."""
        with self._lock:
            if self._running:
                return True
            self._stop_event.clear()
            self._wake_event.clear()
            self._candidate_id = None
            self._candidate_since = None
            self._last_emitted_id = None

        hook_ok = False
        hook_obj: Any = None
        if self._hook_factory is not None:
            try:
                hook_obj = self._hook_factory(self._on_hook_event)
                if hook_obj is not None and bool(hook_obj.start()):
                    hook_ok = True
                elif hook_obj is not None:
                    with contextlib.suppress(Exception):
                        hook_obj.stop()
                    hook_obj = None
            except Exception:
                logger.warning(
                    "ForegroundWinEventHook indisponível; ativando polling fallback.",
                    exc_info=True,
                )
                hook_obj = None
                hook_ok = False

        stop_event = self._stop_event
        wake_event = self._wake_event
        with self._lock:
            self._running = True
            self._using_poll_fallback = not hook_ok
            self._hook = hook_obj
            thread = threading.Thread(
                target=self._run_loop,
                args=(stop_event, wake_event, not hook_ok),
                name="MackerProfileWatcher",
                daemon=True,
            )
            self._thread = thread

        thread.start()
        return True

    def stop(self, *, wait: bool = False) -> None:
        """Encerra hook e/ou thread de polling de forma limpa."""
        with self._lock:
            self._running = False
            self._using_poll_fallback = False
            self._stop_event.set()
            self._wake_event.set()
            hook_obj = self._hook
            self._hook = None
            thread = self._thread
            self._thread = None
            self._candidate_id = None
            self._candidate_since = None
            self._last_emitted_id = None

        if hook_obj is not None:
            with contextlib.suppress(Exception):
                hook_obj.stop()

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def _run_loop(
        self,
        stop_event: threading.Event,
        wake_event: threading.Event,
        poll_mode: bool,
    ) -> None:
        while not stop_event.is_set():
            self.evaluate_now()
            if stop_event.is_set():
                break

            pending_debounce = self._remaining_debounce_s()
            if poll_mode:
                with self._lock:
                    timeout_s: float | None = self._poll_interval_ms / 1000.0
                if pending_debounce is not None and timeout_s is not None:
                    timeout_s = min(timeout_s, pending_debounce)
            else:
                timeout_s = pending_debounce

            wake_event.wait(timeout=timeout_s)
            wake_event.clear()
