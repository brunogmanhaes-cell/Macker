"""Persistência local de estatísticas de uso e macros recentes (sem rede)."""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import shutil
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from macker.core.app_paths import get_user_data_dir
from macker.core.storage import write_json_atomic

logger = logging.getLogger(__name__)

STATS_SCHEMA_VERSION = 1
MAX_RECENT_MACROS = 5


def get_default_stats_path() -> Path:
    """Retorna o caminho padrão de stats.json no diretório de dados do usuário."""
    return get_user_data_dir() / "stats.json"


def _non_negative_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, num)


def _normalize_path_key(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _default_macro_name(path_str: str) -> str:
    p = Path(path_str)
    name = p.name
    if name.lower().endswith(".macker.json"):
        base = name[: -len(".macker.json")]
        if base:
            return base
    return p.stem or name or path_str


def _backup_corrupt_stats(source: Path) -> None:
    if not source.exists() or not source.is_file():
        return
    backup = source.with_name(f"{source.name}.corrupt.bak")
    with contextlib.suppress(OSError):
        shutil.copy2(source, backup)


@dataclass(frozen=True, slots=True)
class RecentMacroEntry:
    """Entrada individual do histórico MRU de macros recentes."""

    path: str
    name: str
    last_used_iso: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "name": self.name,
            "last_used_iso": self.last_used_iso,
        }

    @classmethod
    def from_dict(cls, data: Any) -> RecentMacroEntry | None:
        if not isinstance(data, dict):
            return None
        raw_path = data.get("path")
        if not isinstance(raw_path, str):
            return None
        path_str = raw_path.strip()
        if not path_str:
            return None
        raw_name = data.get("name")
        name_str = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name_str:
            name_str = _default_macro_name(path_str)
        raw_iso = data.get("last_used_iso")
        iso_str = raw_iso.strip() if isinstance(raw_iso, str) else ""
        return cls(path=path_str, name=name_str, last_used_iso=iso_str)


@dataclass
class UsageCounters:
    """Contadores locais acumulados de automação (sessão ou totais)."""

    clicks_sent: int = 0
    key_presses: int = 0
    cycles_completed: int = 0
    automation_ms: int = 0
    focus_pauses: int = 0
    dry_runs_completed: int = 0

    def __post_init__(self) -> None:
        self.clicks_sent = _non_negative_int(self.clicks_sent, 0)
        self.key_presses = _non_negative_int(self.key_presses, 0)
        self.cycles_completed = _non_negative_int(self.cycles_completed, 0)
        self.automation_ms = _non_negative_int(self.automation_ms, 0)
        self.focus_pauses = _non_negative_int(self.focus_pauses, 0)
        self.dry_runs_completed = _non_negative_int(self.dry_runs_completed, 0)

    @property
    def avg_cps(self) -> float:
        if self.automation_ms <= 0:
            return 0.0
        return self.clicks_sent / (self.automation_ms / 1000.0)

    def to_dict(self) -> dict[str, int]:
        return {
            "clicks_sent": self.clicks_sent,
            "key_presses": self.key_presses,
            "cycles_completed": self.cycles_completed,
            "automation_ms": self.automation_ms,
            "focus_pauses": self.focus_pauses,
            "dry_runs_completed": self.dry_runs_completed,
        }

    @classmethod
    def from_dict(cls, data: Any) -> UsageCounters:
        if not isinstance(data, dict):
            return cls()
        return cls(
            clicks_sent=_non_negative_int(data.get("clicks_sent", 0), 0),
            key_presses=_non_negative_int(data.get("key_presses", 0), 0),
            cycles_completed=_non_negative_int(data.get("cycles_completed", 0), 0),
            automation_ms=_non_negative_int(data.get("automation_ms", 0), 0),
            focus_pauses=_non_negative_int(data.get("focus_pauses", 0), 0),
            dry_runs_completed=_non_negative_int(data.get("dry_runs_completed", 0), 0),
        )

    def copy(self) -> UsageCounters:
        return UsageCounters(
            clicks_sent=self.clicks_sent,
            key_presses=self.key_presses,
            cycles_completed=self.cycles_completed,
            automation_ms=self.automation_ms,
            focus_pauses=self.focus_pauses,
            dry_runs_completed=self.dry_runs_completed,
        )

    def reset(self) -> None:
        self.clicks_sent = 0
        self.key_presses = 0
        self.cycles_completed = 0
        self.automation_ms = 0
        self.focus_pauses = 0
        self.dry_runs_completed = 0


class UsageStatsService:
    """Serviço thread-safe de estatísticas locais de sessão/totais e macros recentes."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        auto_load: bool = True,
    ) -> None:
        self._path = Path(path) if path is not None else get_default_stats_path()
        self._lock = threading.Lock()
        self._session = UsageCounters()
        self._totals = UsageCounters()
        self._recent_macros: list[RecentMacroEntry] = []
        if auto_load:
            self.load()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def session(self) -> UsageCounters:
        with self._lock:
            return self._session.copy()

    @property
    def totals(self) -> UsageCounters:
        with self._lock:
            return self._totals.copy()

    @property
    def recent_macros(self) -> list[RecentMacroEntry]:
        with self._lock:
            return list(self._recent_macros)

    def _build_payload_locked(self) -> dict[str, Any]:
        return {
            "version": STATS_SCHEMA_VERSION,
            "totals": self._totals.to_dict(),
            "recent_macros": [entry.to_dict() for entry in self._recent_macros],
        }

    def _save_locked(self) -> Path:
        return write_json_atomic(self._path, self._build_payload_locked())

    def load(self) -> None:
        if not self._path.exists():
            with self._lock:
                self._totals = UsageCounters()
                self._recent_macros = []
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, dict):
                raise ValueError("Raiz de stats.json deve ser um objeto JSON.")
        except Exception as exc:
            logger.warning(
                "Falha ao ler %s, criando backup e reiniciando estatísticas: %s",
                self._path,
                exc,
            )
            _backup_corrupt_stats(self._path)
            with self._lock:
                self._totals = UsageCounters()
                self._recent_macros = []
            return

        totals = UsageCounters.from_dict(raw.get("totals"))
        recents: list[RecentMacroEntry] = []
        seen_keys: set[str] = set()
        raw_recents = raw.get("recent_macros")
        if isinstance(raw_recents, list):
            for item in raw_recents:
                entry = RecentMacroEntry.from_dict(item)
                if entry is None:
                    continue
                key = _normalize_path_key(entry.path)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                recents.append(entry)
                if len(recents) >= MAX_RECENT_MACROS:
                    break

        with self._lock:
            self._totals = totals
            self._recent_macros = recents

    def save(self) -> Path:
        with self._lock:
            return self._save_locked()

    def record_recent_macro(
        self,
        path: str | Path,
        *,
        name: str | None = None,
        save: bool = True,
    ) -> None:
        path_str = str(path).strip()
        if not path_str:
            return
        key = _normalize_path_key(path_str)
        entry_name = name.strip() if isinstance(name, str) else ""
        if not entry_name:
            entry_name = _default_macro_name(path_str)
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        new_entry = RecentMacroEntry(
            path=path_str,
            name=entry_name,
            last_used_iso=timestamp,
        )
        with self._lock:
            updated = [
                entry
                for entry in self._recent_macros
                if _normalize_path_key(entry.path) != key
            ]
            updated.insert(0, new_entry)
            self._recent_macros = updated[:MAX_RECENT_MACROS]
            if save:
                self._save_locked()

    def remove_missing_or_path(
        self,
        path: str | Path | None = None,
        *,
        save: bool = True,
    ) -> int:
        target_key = _normalize_path_key(path) if path is not None else None
        with self._lock:
            if target_key is not None:
                kept = [
                    entry
                    for entry in self._recent_macros
                    if _normalize_path_key(entry.path) != target_key
                ]
            else:
                kept = [
                    entry
                    for entry in self._recent_macros
                    if Path(entry.path).is_file()
                ]
            removed = len(self._recent_macros) - len(kept)
            self._recent_macros = kept
            if save and removed > 0:
                self._save_locked()
            return removed

    def add_run_sample(
        self,
        *,
        clicks_sent: int = 0,
        key_presses: int = 0,
        cycles_completed: int = 0,
        automation_ms: int = 0,
        save: bool = False,
    ) -> None:
        c = _non_negative_int(clicks_sent, 0)
        k = _non_negative_int(key_presses, 0)
        cy = _non_negative_int(cycles_completed, 0)
        ms = _non_negative_int(automation_ms, 0)
        with self._lock:
            self._session.clicks_sent += c
            self._session.key_presses += k
            self._session.cycles_completed += cy
            self._session.automation_ms += ms
            self._totals.clicks_sent += c
            self._totals.key_presses += k
            self._totals.cycles_completed += cy
            self._totals.automation_ms += ms
            if save:
                self._save_locked()

    def record_focus_pause(self, *, save: bool = False) -> None:
        with self._lock:
            self._session.focus_pauses += 1
            self._totals.focus_pauses += 1
            if save:
                self._save_locked()

    def record_dry_run_completed(self, *, save: bool = False) -> None:
        with self._lock:
            self._session.dry_runs_completed += 1
            self._totals.dry_runs_completed += 1
            if save:
                self._save_locked()

    def reset_all(self, *, save: bool = True) -> None:
        with self._lock:
            self._session.reset()
            self._totals.reset()
            self._recent_macros = []
            if save:
                self._save_locked()
