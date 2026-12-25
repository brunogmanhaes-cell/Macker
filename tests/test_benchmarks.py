"""Testes TDD da suíte offline de benchmarks (item 4.6) e flag --benchmark-startup (item 4.7)."""

from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from macker.main import parse_cli_args
from macker.native.win32_input import InputBackend

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_QT_MODULES = (
    "PySide6.QtCharts",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg",
)


def _load_benchmark_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "macker_benchmark_script", ROOT / "scripts" / "benchmark.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_benchmark_percentiles_and_stats_math() -> None:
    bench = _load_benchmark_module()

    empty = bench.compute_percentiles([])
    assert empty == {
        "min": 0.0,
        "p50": 0.0,
        "p95": 0.0,
        "p99": 0.0,
        "max": 0.0,
        "mean": 0.0,
    }

    single = bench.compute_percentiles([7.5])
    assert single == {
        "min": 7.5,
        "p50": 7.5,
        "p95": 7.5,
        "p99": 7.5,
        "max": 7.5,
        "mean": 7.5,
    }

    samples = [10.0, 2.0, 8.0, 4.0, 6.0, 12.0, 14.0, 16.0, 18.0, 20.0]
    stats = bench.compute_percentiles(samples)
    assert stats["min"] == pytest.approx(2.0)
    assert stats["max"] == pytest.approx(20.0)
    assert stats["mean"] == pytest.approx(11.0)
    assert stats["min"] <= stats["p50"] <= stats["p95"] <= stats["p99"] <= stats["max"]


def test_process_cpu_sampler_handles_zero_wall_zero_cpu_and_api_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bench = _load_benchmark_module()

    # Garante conversão 64-bit unsigned FILETIME acima de 32-bit sem overflow
    high_val = 0x0000_0003
    low_val = 0x1234_5678
    expected_s = ((high_val << 32) | low_val) * 1e-7
    assert bench.filetime_to_seconds(high_val, low_val) == pytest.approx(expected_s, rel=1e-12)

    # Caso 1: delta_wall_s == 0.0 (não divide por zero)
    sampler_zero_wall = bench.ProcessCpuSampler(
        clock=lambda: 100.0,
        cpu_reader=lambda: 1.0,
        cpu_count=8,
    )
    sampler_zero_wall.start()
    res_zero_wall = sampler_zero_wall.stop()
    assert res_zero_wall["delta_wall_s"] == 0.0
    assert res_zero_wall["cpu_pct_single_core"] == 0.0
    assert res_zero_wall["cpu_pct_total"] == 0.0

    # Caso 2: delta_cpu_s == 0.0 (janela menor que tick do Windows)
    ticks = iter([10.0, 10.5])
    sampler_zero_cpu = bench.ProcessCpuSampler(
        clock=lambda: next(ticks),
        cpu_reader=lambda: 5.0,
        cpu_count=4,
    )
    sampler_zero_cpu.start()
    res_zero_cpu = sampler_zero_cpu.stop()
    assert res_zero_cpu["delta_wall_s"] == pytest.approx(0.5)
    assert res_zero_cpu["delta_cpu_s"] == 0.0
    assert res_zero_cpu["cpu_pct_single_core"] == 0.0
    assert res_zero_cpu["cpu_pct_total"] == 0.0

    # Caso 3: Mock direto de ctypes.windll.kernel32.GetProcessTimes com valores > 32-bit e falha
    calls = {"n": 0}

    def _fake_get_process_times(
        _handle: Any,
        _creation: Any,
        _exit: Any,
        kernel_ft: Any,
        user_ft: Any,
    ) -> int:
        calls["n"] += 1
        if calls["n"] == 1:
            # > 32-bit base timestamp
            kernel_ft._obj.dwHighDateTime = 2
            kernel_ft._obj.dwLowDateTime = 10_000_000
            user_ft._obj.dwHighDateTime = 1
            user_ft._obj.dwLowDateTime = 5_000_000
            return 1
        if calls["n"] == 2:
            # +0.25s kernel, +0.25s user => +0.50s total CPU
            kernel_ft._obj.dwHighDateTime = 2
            kernel_ft._obj.dwLowDateTime = 12_500_000
            user_ft._obj.dwHighDateTime = 1
            user_ft._obj.dwLowDateTime = 7_500_000
            return 1
        return 0  # falha de API

    fake_kernel32 = SimpleNamespace(
        GetCurrentProcess=lambda: -1,
        GetProcessTimes=_fake_get_process_times,
    )
    fake_windll = SimpleNamespace(kernel32=fake_kernel32)
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)

    wall_iter = iter([1.0, 2.0, 3.0, 4.0])
    sampler_ok = bench.ProcessCpuSampler(
        clock=lambda: next(wall_iter),
        cpu_count=4,
    )
    sampler_ok.start()
    res_ok = sampler_ok.stop()
    assert res_ok["api_ok"] == 1.0
    assert res_ok["delta_cpu_s"] == pytest.approx(0.5, rel=1e-6)
    assert res_ok["cpu_pct_single_core"] == pytest.approx(50.0, rel=1e-5)
    assert res_ok["cpu_pct_total"] == pytest.approx(12.5, rel=1e-5)

    sampler_fail = bench.ProcessCpuSampler(
        clock=lambda: next(wall_iter),
        cpu_count=4,
    )
    sampler_fail.start()
    res_fail = sampler_fail.stop()
    assert res_fail["api_ok"] == 0.0
    assert res_fail["cpu_pct_single_core"] == 0.0
    assert res_fail["cpu_pct_total"] == 0.0


def test_benchmark_suite_quick_mode_offline_uses_null_backend_and_emits_valid_json_and_markdown(
    tmp_path: Path,
) -> None:
    bench = _load_benchmark_module()

    backend = bench.NullInputBackend()
    assert isinstance(backend, InputBackend)
    raw_backend: Any = backend
    raw_backend.key_down(0x41, 0x1E, False)
    raw_backend.key_up(0x41, 0x1E, False)
    raw_backend.mouse_move(10, 20)
    raw_backend.mouse_down("left", 10, 20)
    raw_backend.mouse_up("left", 10, 20)
    raw_backend.mouse_click("left", 10, 20)
    raw_backend.mouse_wheel(120, 10, 20)
    assert len(raw_backend.refresh_virtual_desktop_metrics()) == 4
    assert raw_backend.total_events == 7

    json_out = tmp_path / "bench.json"
    md_out = tmp_path / "bench.md"
    exit_code = bench.main(
        [
            "--quick",
            "--no-gui",
            "--json",
            str(json_out),
            "--markdown",
            str(md_out),
        ]
    )
    assert exit_code == 0
    assert json_out.is_file()
    assert md_out.is_file()

    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["offline"] is True
    assert payload["quick"] is True
    assert payload["input_backend"] == "NullInputBackend"
    assert "environment" in payload
    assert "timer" in payload and payload["timer"] is not None
    assert "autoclicker" in payload and payload["autoclicker"] is not None
    assert "scale" in payload and payload["scale"] is not None
    assert payload["scale"]["gui_skipped"] is True

    for mode_key in ("kernel_0ms", "hybrid_3ms"):
        jit = payload["timer"]["modes"][mode_key]["jitter_abs_ms"]
        assert jit["min"] <= jit["p50"] <= jit["p95"] <= jit["p99"] <= jit["max"]

    for mode_key in ("batch_hold_0ms", "hold_10ms"):
        mode_data = payload["autoclicker"]["modes"][mode_key]
        assert mode_data["clicks"] > 0
        assert mode_data["effective_cps"] >= 0.0

    md_text = md_out.read_text(encoding="utf-8")
    assert "## Benchmarks Macker" in md_text
    assert "| Cenário | Modo | Métrica | Valor |" in md_text
    assert "NullInputBackend" in md_text

    for forbidden in FORBIDDEN_QT_MODULES:
        assert forbidden not in sys.modules


def test_benchmark_scale_10000_events_schedule_and_model_deterministic() -> None:
    bench = _load_benchmark_module()

    doc_a = bench.build_synthetic_document(event_count=10_000, seed=123)
    doc_b = bench.build_synthetic_document(event_count=10_000, seed=123)
    assert len(doc_a.keyboard_actions) + len(doc_a.mouse_events) == 10_000
    assert doc_a.to_dict() == doc_b.to_dict()

    scale_res = bench.benchmark_scale(event_count=10_000, seed=123, no_gui=False)
    assert scale_res["event_count"] == 10_000
    assert scale_res["schedule_len"] > 10_000
    assert scale_res["build_schedule_ms"] >= 0.0
    assert scale_res["gui_skipped"] is False
    assert isinstance(scale_res["timeline_model_set_items_ms"], float)
    assert isinstance(scale_res["timeline_canvas_set_items_and_repaint_ms"], float)


def test_parse_cli_args_benchmark_startup_and_output_flags() -> None:
    out_file = Path("startup_bench.json")
    parsed = parse_cli_args(["--benchmark-startup", "--benchmark-output", str(out_file)])
    assert parsed.benchmark_startup is True
    assert parsed.benchmark_output == out_file
    assert parsed.macro_file is None

    parsed_eq = parse_cli_args(["--benchmark-startup", "--benchmark-output=out.json"])
    assert parsed_eq.benchmark_startup is True
    assert parsed_eq.benchmark_output == Path("out.json")
    assert parsed_eq.macro_file is None


def test_benchmark_startup_exits_cleanly_without_hanging_event_loop(
    tmp_path: Path,
) -> None:
    out_json = tmp_path / "startup.json"
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["APPDATA"] = str(tmp_path / "appdata")
    env["MACKER_BENCHMARK_DATA_DIR"] = str(tmp_path / "bench_data")
    existing_py = env.get("PYTHONPATH", "")
    src_dir = str(ROOT / "src")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_py}" if existing_py else src_dir

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "macker.main",
            "--benchmark-startup",
            "--benchmark-output",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert out_json.is_file()
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert float(payload["startup_ms"]) > 0.0
    assert isinstance(payload["version"], str) and payload["version"]
