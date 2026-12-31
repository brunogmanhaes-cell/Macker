"""Testes do UsageStatsService local/offline (v3.8.0 - 5.8)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from macker.core.usage_stats import (
    MAX_RECENT_MACROS,
    UsageCounters,
    UsageStatsService,
)


def test_usage_stats_atomic_persistence_and_avg_cps(tmp_path: Path) -> None:
    stats_path = tmp_path / "stats.json"
    svc = UsageStatsService(stats_path)
    assert svc.totals.avg_cps == 0.0
    assert svc.session.avg_cps == 0.0

    svc.add_run_sample(
        clicks_sent=25,
        key_presses=10,
        cycles_completed=2,
        automation_ms=2500,
        save=True,
    )
    svc.record_focus_pause(save=True)

    assert stats_path.is_file()
    assert svc.session.clicks_sent == 25
    assert svc.session.avg_cps == pytest.approx(10.0)
    assert svc.totals.focus_pauses == 1

    reloaded = UsageStatsService(stats_path)
    assert reloaded.session.clicks_sent == 0
    assert reloaded.totals.clicks_sent == 25
    assert reloaded.totals.key_presses == 10
    assert reloaded.totals.cycles_completed == 2
    assert reloaded.totals.automation_ms == 2500
    assert reloaded.totals.focus_pauses == 1
    assert reloaded.totals.avg_cps == pytest.approx(10.0)


def test_usage_stats_recent_macros_cap_and_case_insensitive_dedup(
    tmp_path: Path,
) -> None:
    stats_path = tmp_path / "stats.json"
    svc = UsageStatsService(stats_path)

    for idx in range(7):
        svc.record_recent_macro(tmp_path / f"Macro_{idx}.macker.json", save=False)

    assert len(svc.recent_macros) == MAX_RECENT_MACROS == 5
    assert [e.name for e in svc.recent_macros] == [
        "Macro_6",
        "Macro_5",
        "Macro_4",
        "Macro_3",
        "Macro_2",
    ]

    # Re-opening with different casing moves to top without duplicating
    svc.record_recent_macro(tmp_path / "macro_3.macker.json", name="Macro_3", save=True)
    assert len(svc.recent_macros) == 5
    assert svc.recent_macros[0].name == "Macro_3"
    assert sum(1 for e in svc.recent_macros if e.name.lower() == "macro_3") == 1


def test_dry_run_completed_does_not_inflate_real_counters(tmp_path: Path) -> None:
    svc = UsageStatsService(tmp_path / "stats.json")
    svc.record_dry_run_completed(save=True)
    svc.record_dry_run_completed(save=True)

    for counters in (svc.session, svc.totals):
        assert counters.dry_runs_completed == 2
        assert counters.clicks_sent == 0
        assert counters.key_presses == 0
        assert counters.cycles_completed == 0
        assert counters.automation_ms == 0
        assert counters.avg_cps == 0.0


def test_corrupt_stats_json_creates_backup_and_recovers(tmp_path: Path) -> None:
    stats_path = tmp_path / "stats.json"
    stats_path.write_text("{corrupt json", encoding="utf-8")

    svc = UsageStatsService(stats_path)
    assert svc.totals == UsageCounters()
    assert svc.recent_macros == []

    bak = tmp_path / "stats.json.corrupt.bak"
    assert bak.is_file()
    assert bak.read_text(encoding="utf-8") == "{corrupt json"

    svc.record_dry_run_completed(save=True)
    raw = json.loads(stats_path.read_text(encoding="utf-8"))
    assert raw["totals"]["dry_runs_completed"] == 1


def test_usage_stats_reset_and_remove_missing(tmp_path: Path) -> None:
    existing = tmp_path / "exists.macker.json"
    existing.write_text("{}", encoding="utf-8")
    missing = tmp_path / "missing.macker.json"

    svc = UsageStatsService(tmp_path / "stats.json")
    svc.record_recent_macro(existing, save=False)
    svc.record_recent_macro(missing, save=False)
    removed = svc.remove_missing_or_path(None, save=True)
    assert removed == 1
    assert len(svc.recent_macros) == 1

    svc.add_run_sample(clicks_sent=5, automation_ms=500, save=False)
    svc.reset_all(save=True)
    assert svc.session == UsageCounters()
    assert svc.totals == UsageCounters()
    assert svc.recent_macros == []


def test_usage_stats_module_has_zero_network_imports() -> None:
    src_path = Path("src/macker/core/usage_stats.py")
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    forbidden = ("urllib", "http", "socket", "ssl", "requests", "QtNetwork")
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                for bad in forbidden:
                    if alias.name == bad or alias.name.startswith(f"{bad}.") or bad in alias.name.split("."):
                        hits.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for bad in forbidden:
                if mod == bad or mod.startswith(f"{bad}.") or bad in mod.split("."):
                    hits.append(mod)
            for alias in node.names:
                if alias.name in forbidden:
                    hits.append(f"{mod}.{alias.name}")
    assert hits == [], f"Imports de rede proibidos encontrados: {hits}"
