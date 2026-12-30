"""Serviço independente de Key Holder (multi-tecla/multi-botão, auto-repress, press-to-release e target-lost)."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from macker.models import KeyHolderConfig, KeyHolderSlot, TargetWindowConfig
from macker.native.high_res_timer import wait_until
from macker.native.win32_input import InputBackend
from macker.native.win32_window import (
    TargetWindowStatus,
    get_foreground_window_info,
    inspect_target_window_status,
)

from .target_safety import TargetLostCallback, TargetLostReason, TargetLostTracker

KeyHolderState = Literal["idle", "running", "paused_focus", "paused_user"]
WaitFn = Callable[[float, threading.Event | None], bool]

_AUTO_REPRESS_GAP_S = 0.002
_PRESS_TO_RELEASE_DEBOUNCE_S = 0.015
_ACTIVE_KEY_POLL_S = 0.010
_IDLE_POLL_S = 0.050


@dataclass(frozen=True, slots=True)
class SlotRuntimeState:
    """Snapshot imutável do estado em execução de um slot do Key Holder."""

    slot_id: str
    active: bool
    held_down: bool
    paused_by_key: bool
    paused_by_focus: bool
    last_repress_t: float
    repress_count: int


@dataclass
class _SlotEntry:
    slot: KeyHolderSlot
    active: bool = False
    held_down: bool = False
    held_key: tuple[int, int, bool] | None = None
    held_button: str | None = None
    paused_by_key: bool = False
    paused_by_focus: bool = False
    last_repress_t: float = 0.0
    repress_count: int = 0
    pause_release_since: float | None = None

    def to_snapshot(self) -> SlotRuntimeState:
        return SlotRuntimeState(
            slot_id=self.slot.id,
            active=self.active,
            held_down=self.held_down,
            paused_by_key=self.paused_by_key,
            paused_by_focus=self.paused_by_focus,
            last_repress_t=self.last_repress_t,
            repress_count=self.repress_count,
        )


def _slot_target_signature(
    slot: KeyHolderSlot,
) -> tuple[str, int, int, bool, str]:
    if slot.target_kind == "mouse":
        return ("mouse", 0, 0, False, slot.mouse_button)
    return ("keyboard", slot.vk_code, slot.scan_code, slot.extended, "")


class KeyHolderService:
    """Gerencia múltiplos slots de teclas/botões segurados em thread daemon dedicada."""

    def __init__(
        self,
        input_backend: InputBackend,
        *,
        config: KeyHolderConfig | None = None,
        target_window: TargetWindowConfig | None = None,
        clock: Callable[[], float] = time.perf_counter,
        wait_fn: WaitFn | None = None,
        focus_checker: Callable[[TargetWindowConfig], bool] | None = None,
        target_status_checker: Callable[[TargetWindowConfig], TargetWindowStatus]
        | None = None,
        key_state_fn: Callable[[int], bool] | None = None,
        on_state_changed: Callable[[KeyHolderState], None] | None = None,
        on_snapshot_changed: Callable[[dict[str, SlotRuntimeState]], None] | None = None,
        on_target_lost: TargetLostCallback | None = None,
    ) -> None:
        self._input = input_backend
        self._clock = clock
        self._custom_wait_fn = wait_fn
        self._focus_checker = focus_checker
        self._target_status_checker = target_status_checker
        self._key_state_fn = key_state_fn
        self._on_state_changed = on_state_changed
        self._on_snapshot_changed = on_snapshot_changed
        self._on_target_lost = on_target_lost

        # Hierarquia estrita de locks: _io_lock -> _lock.
        # _lock NUNCA é mantido ao chamar input_backend ou callbacks.
        self._io_lock = threading.Lock()
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_starting = False
        self._run_id = 0
        self._state: KeyHolderState = "idle"
        self._user_paused = False
        self._target_lost_tracker = TargetLostTracker()
        self._last_emitted_snapshot: dict[str, SlotRuntimeState] = {}

        cfg = (
            KeyHolderConfig.from_dict(config.to_dict())
            if config is not None
            else KeyHolderConfig()
        )
        self._config = cfg
        self._target_window = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )
        self._entries: dict[str, _SlotEntry] = {
            slot.id: _SlotEntry(slot=slot) for slot in cfg.slots
        }

    @property
    def state(self) -> KeyHolderState:
        with self._lock:
            return self._state

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._state != "idle"

    def _check_target_status(self, target: TargetWindowConfig) -> TargetWindowStatus:
        if not target.is_window_targeted:
            return "any"
        if self._target_status_checker is not None:
            return self._target_status_checker(target)
        if self._focus_checker is not None:
            return "focused" if self._focus_checker(target) else "unfocused"
        return inspect_target_window_status(target, get_foreground_window_info())

    def _safe_is_vk_down(self, vk: int) -> bool:
        if self._key_state_fn is None:
            return False
        try:
            return bool(self._key_state_fn(vk))
        except Exception:
            return False

    def _sleep_interval(
        self, target_t: float, stop_event: threading.Event
    ) -> bool:
        if stop_event.is_set():
            return False
        if self._custom_wait_fn is not None:
            return self._custom_wait_fn(target_t, stop_event)
        while not stop_event.is_set():
            if self._wake_event.is_set():
                return True
            remaining = target_t - self._clock()
            if remaining <= 0.0:
                return True
            self._wake_event.wait(timeout=min(remaining, 0.025))
        return False

    def _sleep_exact(
        self, target_t: float, stop_event: threading.Event
    ) -> bool:
        if stop_event.is_set():
            return False
        if self._custom_wait_fn is not None:
            return self._custom_wait_fn(target_t, stop_event)
        return wait_until(
            target_t,
            stop_event=stop_event,
            clock=self._clock,
            spin_window_s=0.0,
        )

    def _release_items(
        self, items: list[tuple[tuple[int, int, bool] | None, str | None]]
    ) -> None:
        for held_key, held_button in items:
            if held_button is not None:
                with contextlib.suppress(Exception):
                    self._input.mouse_up(held_button)
            if held_key is not None:
                vk, sc, ext = held_key
                with contextlib.suppress(Exception):
                    self._input.key_up(vk, sc, ext)

    def _compute_aggregate_state_locked(self) -> KeyHolderState:
        active_entries = [
            e for e in self._entries.values() if e.active and e.slot.enabled
        ]
        if not active_entries:
            return "idle"
        if self._user_paused:
            return "paused_user"
        if all(e.paused_by_focus for e in active_entries):
            return "paused_focus"
        return "running"

    def _collect_emissions_locked(
        self, *, force_state: KeyHolderState | None = None
    ) -> tuple[
        KeyHolderState | None,
        dict[str, SlotRuntimeState] | None,
    ]:
        state_to_emit: KeyHolderState | None = None
        if force_state is not None and self._state != force_state:
            self._state = force_state
            state_to_emit = force_state

        snap_to_emit: dict[str, SlotRuntimeState] | None = None
        if self._on_snapshot_changed is not None:
            snap = {sid: entry.to_snapshot() for sid, entry in self._entries.items()}
            if snap != self._last_emitted_snapshot:
                self._last_emitted_snapshot = snap
                snap_to_emit = dict(snap)
        return state_to_emit, snap_to_emit

    def _dispatch_callbacks(
        self,
        *,
        state: KeyHolderState | None = None,
        snapshot: dict[str, SlotRuntimeState] | None = None,
        alerts: list[tuple[TargetWindowStatus, TargetLostReason]] | None = None,
    ) -> None:
        if alerts and self._on_target_lost is not None:
            for status, reason in alerts:
                self._on_target_lost(status, reason)
        if state is not None and self._on_state_changed is not None:
            self._on_state_changed(state)
        if snapshot is not None and self._on_snapshot_changed is not None:
            self._on_snapshot_changed(snapshot)

    def _ensure_worker_started_locked(self) -> threading.Thread | None:
        thread = self._thread
        if self._thread_starting or (
            thread is not None
            and thread.is_alive()
            and not self._stop_event.is_set()
        ):
            return None
        self._run_id += 1
        run_id = self._run_id
        stop_event = threading.Event()
        self._stop_event = stop_event
        self._target_lost_tracker.reset()
        self._wake_event.clear()
        new_thread = threading.Thread(
            target=self._run_worker,
            args=(run_id, stop_event),
            name=f"MackerKeyHolder-{run_id}",
            daemon=True,
        )
        self._thread = new_thread
        self._thread_starting = True
        return new_thread

    def _spawn_if_needed(self, thread: threading.Thread | None) -> None:
        if thread is None:
            return
        try:
            thread.start()
        finally:
            with self._lock:
                self._thread_starting = False

    def set_slot_active(self, slot_id: str, active: bool) -> bool:
        """Ativa ou desativa um slot específico do Key Holder."""
        released: list[tuple[tuple[int, int, bool] | None, str | None]] = []
        started: threading.Thread | None = None
        state_to_emit: KeyHolderState | None = None
        snap_to_emit: dict[str, SlotRuntimeState] | None = None

        if active:
            with self._lock:
                entry = self._entries.get(slot_id)
                if entry is None or not entry.slot.enabled:
                    return False
                entry.active = True
                self._user_paused = False
                started = self._ensure_worker_started_locked()
                agg = self._compute_aggregate_state_locked()
                state_to_emit, snap_to_emit = self._collect_emissions_locked(
                    force_state=agg
                )
            self._wake_event.set()
            try:
                self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)
            finally:
                self._spawn_if_needed(started)
            return True

        with self._io_lock:
            with self._lock:
                entry = self._entries.get(slot_id)
                if entry is None:
                    return False
                entry.active = False
                entry.paused_by_key = False
                entry.paused_by_focus = False
                entry.pause_release_since = None
                if entry.held_down or entry.held_key is not None or entry.held_button is not None:
                    released.append((entry.held_key, entry.held_button))
                    entry.held_down = False
                    entry.held_key = None
                    entry.held_button = None
                agg = self._compute_aggregate_state_locked()
                if agg == "idle":
                    self._stop_event.set()
                state_to_emit, snap_to_emit = self._collect_emissions_locked(
                    force_state=agg
                )
            if released:
                self._release_items(released)

        self._wake_event.set()
        self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)
        return True

    def toggle_slot(self, slot_id: str) -> bool:
        """Alterna o estado ativo de um slot específico."""
        with self._lock:
            entry = self._entries.get(slot_id)
            if entry is None:
                return False
            target_active = not entry.active
            if target_active and not entry.slot.enabled:
                return False
        return self.set_slot_active(slot_id, target_active)

    def start_all(self) -> int:
        """Ativa todos os slots habilitados e inicia o worker se necessário."""
        started: threading.Thread | None = None
        state_to_emit: KeyHolderState | None = None
        snap_to_emit: dict[str, SlotRuntimeState] | None = None
        activated = 0

        with self._lock:
            for entry in self._entries.values():
                if entry.slot.enabled:
                    entry.active = True
                    activated += 1
            if activated == 0:
                return 0
            self._user_paused = False
            started = self._ensure_worker_started_locked()
            agg = self._compute_aggregate_state_locked()
            state_to_emit, snap_to_emit = self._collect_emissions_locked(
                force_state=agg
            )

        self._wake_event.set()
        try:
            self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)
        finally:
            self._spawn_if_needed(started)
        return activated

    def stop_all(self, *, wait: bool = False) -> None:
        """Desativa todos os slots, solicita parada do worker e libera tudo."""
        released: list[tuple[tuple[int, int, bool] | None, str | None]] = []
        state_to_emit: KeyHolderState | None = None
        snap_to_emit: dict[str, SlotRuntimeState] | None = None
        thread: threading.Thread | None

        with self._io_lock:
            with self._lock:
                self._user_paused = False
                self._target_lost_tracker.reset()
                self._stop_event.set()
                thread = self._thread
                for entry in self._entries.values():
                    entry.active = False
                    entry.paused_by_key = False
                    entry.paused_by_focus = False
                    entry.pause_release_since = None
                    if (
                        entry.held_down
                        or entry.held_key is not None
                        or entry.held_button is not None
                    ):
                        released.append((entry.held_key, entry.held_button))
                        entry.held_down = False
                        entry.held_key = None
                        entry.held_button = None
                state_to_emit, snap_to_emit = self._collect_emissions_locked(
                    force_state="idle"
                )
            if released:
                self._release_items(released)

        self._wake_event.set()
        self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def pause_by_user(self) -> bool:
        """Pausa todos os slots por ação do usuário com Safety Release imediato."""
        released: list[tuple[tuple[int, int, bool] | None, str | None]] = []
        state_to_emit: KeyHolderState | None = None
        snap_to_emit: dict[str, SlotRuntimeState] | None = None

        with self._io_lock:
            with self._lock:
                if self._state == "idle" or self._user_paused:
                    return False
                self._user_paused = True
                for entry in self._entries.values():
                    if (
                        entry.held_down
                        or entry.held_key is not None
                        or entry.held_button is not None
                    ):
                        released.append((entry.held_key, entry.held_button))
                        entry.held_down = False
                        entry.held_key = None
                        entry.held_button = None
                state_to_emit, snap_to_emit = self._collect_emissions_locked(
                    force_state="paused_user"
                )
            if released:
                self._release_items(released)

        self._wake_event.set()
        self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)
        return True

    def resume_by_user(self) -> bool:
        """Retoma execução previamente pausada pelo usuário."""
        state_to_emit: KeyHolderState | None = None
        snap_to_emit: dict[str, SlotRuntimeState] | None = None

        with self._lock:
            if not self._user_paused:
                return False
            self._user_paused = False
            agg = self._compute_aggregate_state_locked()
            state_to_emit, snap_to_emit = self._collect_emissions_locked(
                force_state=agg
            )

        self._wake_event.set()
        self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)
        return True

    def get_held_vks_and_buttons(self) -> tuple[set[int], set[str]]:
        """Retorna os VKs e botões de mouse atualmente pressionados pelo serviço."""
        vks: set[int] = set()
        buttons: set[str] = set()
        with self._lock:
            for entry in self._entries.values():
                if entry.held_key is not None:
                    vks.add(entry.held_key[0])
                if entry.held_button is not None:
                    buttons.add(entry.held_button)
        return vks, buttons

    def get_snapshot(self) -> dict[str, SlotRuntimeState]:
        """Retorna snapshot imutável do estado atual de todos os slots."""
        with self._lock:
            return {sid: entry.to_snapshot() for sid, entry in self._entries.items()}

    def update_config(
        self,
        config: KeyHolderConfig,
        *,
        target_window: TargetWindowConfig | None = None,
    ) -> None:
        """Atualiza configuração em quente liberando slots removidos/desabilitados/alterados."""
        new_cfg = KeyHolderConfig.from_dict(config.to_dict())
        new_target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else None
        )
        released: list[tuple[tuple[int, int, bool] | None, str | None]] = []
        state_to_emit: KeyHolderState | None = None
        snap_to_emit: dict[str, SlotRuntimeState] | None = None

        with self._io_lock:
            with self._lock:
                self._config = new_cfg
                if new_target is not None:
                    self._target_window = new_target
                    self._target_lost_tracker.reset()

                new_entries: dict[str, _SlotEntry] = {}
                new_ids = {s.id for s in new_cfg.slots}

                for old_id, old_entry in self._entries.items():
                    if old_id not in new_ids:
                        if (
                            old_entry.held_down
                            or old_entry.held_key is not None
                            or old_entry.held_button is not None
                        ):
                            released.append((old_entry.held_key, old_entry.held_button))

                for slot in new_cfg.slots:
                    existing = self._entries.get(slot.id)
                    if existing is None:
                        new_entries[slot.id] = _SlotEntry(slot=slot)
                        continue
                    target_changed = _slot_target_signature(
                        existing.slot
                    ) != _slot_target_signature(slot)
                    existing.slot = slot
                    if not slot.enabled or target_changed:
                        if (
                            existing.held_down
                            or existing.held_key is not None
                            or existing.held_button is not None
                        ):
                            released.append((existing.held_key, existing.held_button))
                            existing.held_down = False
                            existing.held_key = None
                            existing.held_button = None
                        if not slot.enabled:
                            existing.active = False
                            existing.paused_by_key = False
                            existing.paused_by_focus = False
                            existing.pause_release_since = None
                    new_entries[slot.id] = existing

                self._entries = new_entries
                agg = self._compute_aggregate_state_locked()
                if agg == "idle" and self._state != "idle":
                    self._stop_event.set()
                state_to_emit, snap_to_emit = self._collect_emissions_locked(
                    force_state=agg
                )

            if released:
                self._release_items(released)

        self._wake_event.set()
        self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)

    def _release_all_entries_locked(
        self,
    ) -> list[tuple[tuple[int, int, bool] | None, str | None]]:
        released: list[tuple[tuple[int, int, bool] | None, str | None]] = []
        for entry in self._entries.values():
            if (
                entry.held_down
                or entry.held_key is not None
                or entry.held_button is not None
            ):
                released.append((entry.held_key, entry.held_button))
                entry.held_down = False
                entry.held_key = None
                entry.held_button = None
        return released

    def _press_entry_down(self, run_id: int, slot_id: str, now: float) -> bool:
        target_sig: tuple[str, int, int, bool, str] | None = None
        with self._io_lock:
            with self._lock:
                if run_id != self._run_id or self._stop_event.is_set() or self._user_paused:
                    return False
                entry = self._entries.get(slot_id)
                if (
                    entry is None
                    or not entry.active
                    or not entry.slot.enabled
                    or entry.paused_by_focus
                    or entry.paused_by_key
                    or entry.held_down
                ):
                    return False
                target_sig = _slot_target_signature(entry.slot)
                entry.held_down = True
                if target_sig[0] == "mouse":
                    entry.held_button = target_sig[4]
                    entry.held_key = None
                else:
                    entry.held_key = (target_sig[1], target_sig[2], target_sig[3])
                    entry.held_button = None
                entry.last_repress_t = now

            try:
                if target_sig[0] == "mouse":
                    self._input.mouse_down(target_sig[4])
                else:
                    self._input.key_down(target_sig[1], target_sig[2], target_sig[3])
            except Exception:
                with self._lock:
                    entry = self._entries.get(slot_id)
                    if entry is not None:
                        entry.held_down = False
                        entry.held_key = None
                        entry.held_button = None
                raise
        return True

    def _release_single_entry(self, slot_id: str) -> bool:
        released: list[tuple[tuple[int, int, bool] | None, str | None]] = []
        with self._io_lock:
            with self._lock:
                entry = self._entries.get(slot_id)
                if entry is None:
                    return False
                if (
                    entry.held_down
                    or entry.held_key is not None
                    or entry.held_button is not None
                ):
                    released.append((entry.held_key, entry.held_button))
                    entry.held_down = False
                    entry.held_key = None
                    entry.held_button = None
            if released:
                self._release_items(released)
                return True
        return False

    def _repress_entry(
        self,
        run_id: int,
        slot_id: str,
        stop_event: threading.Event,
    ) -> bool:
        if not self._release_single_entry(slot_id):
            return False
        if not self._sleep_exact(self._clock() + _AUTO_REPRESS_GAP_S, stop_event):
            return False

        # Re-check pause keys before re-pressing after the 2 ms gap.
        with self._lock:
            entry = self._entries.get(slot_id)
            if entry is None or not entry.active or not entry.slot.enabled:
                return False
            pause_vks = set(entry.slot.press_to_release_vks) | set(
                self._config.global_pause_vks
            )
            target = self._target_window
            respect_target = entry.slot.respect_target_window

        if self._key_state_fn is not None and pause_vks:
            if any(self._safe_is_vk_down(vk) for vk in pause_vks):
                with self._lock:
                    entry = self._entries.get(slot_id)
                    if entry is not None:
                        entry.paused_by_key = True
                        entry.pause_release_since = None
                return False

        if respect_target and target.is_window_targeted:
            status = self._check_target_status(target)
            if status not in ("any", "focused"):
                return False

        now = self._clock()
        target_sig: tuple[str, int, int, bool, str] | None = None
        with self._io_lock:
            with self._lock:
                if run_id != self._run_id or self._stop_event.is_set() or self._user_paused:
                    return False
                entry = self._entries.get(slot_id)
                if (
                    entry is None
                    or not entry.active
                    or not entry.slot.enabled
                    or entry.paused_by_focus
                    or entry.paused_by_key
                    or entry.held_down
                ):
                    return False
                target_sig = _slot_target_signature(entry.slot)
                entry.held_down = True
                if target_sig[0] == "mouse":
                    entry.held_button = target_sig[4]
                    entry.held_key = None
                else:
                    entry.held_key = (target_sig[1], target_sig[2], target_sig[3])
                    entry.held_button = None
                entry.last_repress_t = now
                entry.repress_count += 1

            try:
                if target_sig[0] == "mouse":
                    self._input.mouse_down(target_sig[4])
                else:
                    self._input.key_down(target_sig[1], target_sig[2], target_sig[3])
            except Exception:
                with self._lock:
                    entry = self._entries.get(slot_id)
                    if entry is not None:
                        entry.held_down = False
                        entry.held_key = None
                        entry.held_button = None
                        entry.repress_count = max(0, entry.repress_count - 1)
                raise
        return True

    def _run_worker(self, run_id: int, stop_event: threading.Event) -> None:
        try:
            while not stop_event.is_set():
                self._wake_event.clear()
                now = self._clock()

                with self._lock:
                    if run_id != self._run_id:
                        return
                    target = self._target_window
                    global_pause_vks = set(self._config.global_pause_vks)
                    user_paused = self._user_paused
                    slot_infos = [
                        (
                            entry.slot.id,
                            entry.active and entry.slot.enabled,
                            entry.slot.respect_target_window,
                            entry.paused_by_focus,
                            entry.paused_by_key,
                            entry.slot.auto_repress_ms,
                            set(entry.slot.press_to_release_vks) | global_pause_vks,
                        )
                        for entry in self._entries.values()
                    ]

                active_infos = [info for info in slot_infos if info[1]]
                if not active_infos:
                    break

                alerts: list[tuple[TargetWindowStatus, TargetLostReason]] = []
                released_now: list[tuple[tuple[int, int, bool] | None, str | None]] = []

                if user_paused:
                    with self._io_lock:
                        with self._lock:
                            released_now = self._release_all_entries_locked()
                            state_to_emit, snap_to_emit = self._collect_emissions_locked(
                                force_state="paused_user"
                            )
                        if released_now:
                            self._release_items(released_now)
                    self._dispatch_callbacks(state=state_to_emit, snapshot=snap_to_emit)
                    if not self._sleep_interval(now + _IDLE_POLL_S, stop_event):
                        break
                    continue

                # 1) Avaliar foco / política target-lost para slots que respeitam a janela alvo.
                needs_target_check = target.is_window_targeted and any(
                    info[2] for info in active_infos
                )
                target_paused = False
                target_stopped = False
                was_any_focus_paused = any(
                    info[2] and info[3] for info in active_infos
                )

                if needs_target_check:
                    status = self._check_target_status(target)
                    transition = self._target_lost_tracker.evaluate(status, target, now)
                    if transition.alert_reason is not None:
                        alerts.append((transition.status, transition.alert_reason))
                    if transition.should_stop:
                        target_stopped = True
                        target_paused = True
                    elif transition.should_pause:
                        target_paused = True
                    elif was_any_focus_paused and target.resume_delay_ms > 0:
                        if not self._sleep_exact(
                            self._clock() + (target.resume_delay_ms / 1000.0),
                            stop_event,
                        ):
                            break
                        now = self._clock()
                        re_status = self._check_target_status(target)
                        re_tr = self._target_lost_tracker.evaluate(
                            re_status, target, now
                        )
                        if re_tr.alert_reason is not None:
                            alerts.append((re_tr.status, re_tr.alert_reason))
                        if re_tr.should_stop:
                            target_stopped = True
                            target_paused = True
                        elif re_tr.should_pause:
                            target_paused = True
                else:
                    self._target_lost_tracker.reset()

                # 2) Avaliar press-to-release para cada slot ativo.
                key_pause_states: dict[str, bool] = {}
                any_key_polling = False
                if self._key_state_fn is not None:
                    for sid, _act, _resp, _pf, _pk, _repress, pause_vks in active_infos:
                        if not pause_vks:
                            key_pause_states[sid] = False
                            continue
                        any_key_polling = True
                        key_pause_states[sid] = any(
                            self._safe_is_vk_down(vk) for vk in pause_vks
                        )

                # 3) Atualizar flags sob _lock e liberar imediatamente slots pausados/parados.
                to_press: list[str] = []
                to_repress: list[str] = []
                next_deadline = now + (
                    _ACTIVE_KEY_POLL_S if any_key_polling else _IDLE_POLL_S
                )

                with self._io_lock:
                    with self._lock:
                        if run_id != self._run_id or stop_event.is_set():
                            return
                        for entry in self._entries.values():
                            if not entry.active or not entry.slot.enabled:
                                continue

                            # Foco / target-lost
                            if entry.slot.respect_target_window and target.is_window_targeted:
                                if target_stopped:
                                    entry.active = False
                                    entry.paused_by_focus = False
                                    entry.paused_by_key = False
                                    entry.pause_release_since = None
                                    if (
                                        entry.held_down
                                        or entry.held_key is not None
                                        or entry.held_button is not None
                                    ):
                                        released_now.append(
                                            (entry.held_key, entry.held_button)
                                        )
                                        entry.held_down = False
                                        entry.held_key = None
                                        entry.held_button = None
                                    continue
                                if target_paused:
                                    entry.paused_by_focus = True
                                    if (
                                        entry.held_down
                                        or entry.held_key is not None
                                        or entry.held_button is not None
                                    ):
                                        released_now.append(
                                            (entry.held_key, entry.held_button)
                                        )
                                        entry.held_down = False
                                        entry.held_key = None
                                        entry.held_button = None
                                    continue
                                entry.paused_by_focus = False
                            else:
                                entry.paused_by_focus = False

                            # Press-to-release com debounce de 15 ms
                            if self._key_state_fn is not None and entry.slot.id in key_pause_states:
                                pause_down = key_pause_states[entry.slot.id]
                                if pause_down:
                                    entry.pause_release_since = None
                                    entry.paused_by_key = True
                                    if (
                                        entry.held_down
                                        or entry.held_key is not None
                                        or entry.held_button is not None
                                    ):
                                        released_now.append(
                                            (entry.held_key, entry.held_button)
                                        )
                                        entry.held_down = False
                                        entry.held_key = None
                                        entry.held_button = None
                                    continue
                                if entry.paused_by_key:
                                    if entry.pause_release_since is None:
                                        entry.pause_release_since = now
                                    elapsed_rel = now - entry.pause_release_since
                                    if elapsed_rel < _PRESS_TO_RELEASE_DEBOUNCE_S:
                                        wait_rem = (
                                            _PRESS_TO_RELEASE_DEBOUNCE_S - elapsed_rel
                                        )
                                        next_deadline = min(next_deadline, now + wait_rem)
                                        continue
                                    entry.paused_by_key = False
                                    entry.pause_release_since = None
                            elif entry.paused_by_key:
                                entry.paused_by_key = False
                                entry.pause_release_since = None

                            # Elegível para segurar / auto-repress
                            if not entry.held_down:
                                to_press.append(entry.slot.id)
                            elif entry.slot.auto_repress_ms > 0:
                                interval_s = entry.slot.auto_repress_ms / 1000.0
                                elapsed = now - entry.last_repress_t
                                if elapsed >= interval_s:
                                    to_repress.append(entry.slot.id)
                                else:
                                    next_deadline = min(
                                        next_deadline,
                                        entry.last_repress_t + interval_s,
                                    )

                    if released_now:
                        self._release_items(released_now)

                # 4) Executar downs e auto-repress fora de _lock.
                for sid in to_press:
                    if stop_event.is_set():
                        break
                    self._press_entry_down(run_id, sid, now)

                for sid in to_repress:
                    if stop_event.is_set():
                        break
                    self._repress_entry(run_id, sid, stop_event)

                # Recalcular deadline após auto-repress e emitir estado/snapshot.
                with self._lock:
                    agg = self._compute_aggregate_state_locked()
                    state_to_emit, snap_to_emit = self._collect_emissions_locked(
                        force_state=agg
                    )
                    now_after = self._clock()
                    for entry in self._entries.values():
                        if (
                            entry.active
                            and entry.slot.enabled
                            and entry.held_down
                            and entry.slot.auto_repress_ms > 0
                        ):
                            next_deadline = min(
                                next_deadline,
                                entry.last_repress_t
                                + (entry.slot.auto_repress_ms / 1000.0),
                            )

                self._dispatch_callbacks(
                    state=state_to_emit,
                    snapshot=snap_to_emit,
                    alerts=alerts,
                )

                if agg == "idle":
                    break

                if next_deadline < now_after:
                    next_deadline = now_after
                if not self._sleep_interval(next_deadline, stop_event):
                    break
        finally:
            released_final: list[tuple[tuple[int, int, bool] | None, str | None]] = []
            state_final: KeyHolderState | None = None
            snap_final: dict[str, SlotRuntimeState] | None = None
            with self._io_lock:
                with self._lock:
                    if run_id == self._run_id:
                        released_final = self._release_all_entries_locked()
                        self._user_paused = False
                        self._target_lost_tracker.reset()
                        for entry in self._entries.values():
                            entry.paused_by_focus = False
                            entry.paused_by_key = False
                            entry.pause_release_since = None
                        state_final, snap_final = self._collect_emissions_locked(
                            force_state="idle"
                        )
                        if self._thread is threading.current_thread():
                            self._thread = None
                if released_final:
                    self._release_items(released_final)
            self._dispatch_callbacks(state=state_final, snapshot=snap_final)


__all__ = [
    "KeyHolderService",
    "KeyHolderState",
    "SlotRuntimeState",
]
