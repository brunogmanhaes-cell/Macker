"""Suíte offline e reproduzível de benchmarks do Macker (Timer, AutoClicker e Escala 10k).

Regras:
- 100% offline: usa exclusivamente NullInputBackend (ZERO SendInput real).
- Zero dependências externas obrigatórias além da stdlib e do próprio projeto (PySide6 opcional via --no-gui).
- Compatível com Windows (kernel32.GetProcessTimes) e degradável com segurança em falhas de API.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import platform
import random
import sys
import time
from collections.abc import Callable, Sequence
from ctypes import wintypes
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import macker
from macker.core.autoclicker import AutoClickerService
from macker.core.editor import MacroEditorService
from macker.core.player import build_schedule
from macker.models import (
    AutoClickerConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)
from macker.native.high_res_timer import HighResolutionTimer, wait_until
from macker.native.win32_input import InputBackend

DEFAULT_SCALE_EVENTS = 10_000
DEFAULT_SCALE_SEED = 42
_FILETIME_TO_SECONDS = 1e-7
_UINT32_MASK = 0xFFFFFFFF

_SYNTH_KEYS: tuple[tuple[int, int, str, bool], ...] = (
    (0x57, 0x11, "W", False),
    (0x41, 0x1E, "A", False),
    (0x53, 0x1F, "S", False),
    (0x44, 0x20, "D", False),
    (0x20, 0x39, "Space", False),
    (0xA0, 0x2A, "LShift", False),
    (0x45, 0x12, "E", False),
    (0x51, 0x10, "Q", False),
)


def compute_percentiles(samples: Sequence[float]) -> dict[str, float]:
    """Calcula min, p50, p95, p99, max e mean com interpolação linear segura."""
    if not samples:
        return {
            "min": 0.0,
            "p50": 0.0,
            "p95": 0.0,
            "p99": 0.0,
            "max": 0.0,
            "mean": 0.0,
        }

    ordered = sorted(float(x) for x in samples)
    n = len(ordered)
    if n == 1:
        val = ordered[0]
        return {
            "min": val,
            "p50": val,
            "p95": val,
            "p99": val,
            "max": val,
            "mean": val,
        }

    def _pct(p: float) -> float:
        rank = (n - 1) * (p / 100.0)
        lo = int(math.floor(rank))
        hi = int(math.ceil(rank))
        if lo == hi:
            return ordered[lo]
        weight = rank - lo
        return ordered[lo] * (1.0 - weight) + ordered[hi] * weight

    return {
        "min": ordered[0],
        "p50": _pct(50.0),
        "p95": _pct(95.0),
        "p99": _pct(99.0),
        "max": ordered[-1],
        "mean": sum(ordered) / float(n),
    }


def filetime_to_seconds(high: int, low: int) -> float:
    """Converte par FILETIME (dwHighDateTime, dwLowDateTime) em segundos sem overflow de 32-bit."""
    ticks = ((int(high) & _UINT32_MASK) << 32) | (int(low) & _UINT32_MASK)
    return float(ticks) * _FILETIME_TO_SECONDS


class NullInputBackend(InputBackend):
    """Implementação no-op completa de InputBackend (zero chamadas Win32 / SendInput)."""

    def __init__(self) -> None:
        self.key_down_count = 0
        self.key_up_count = 0
        self.mouse_move_count = 0
        self.mouse_down_count = 0
        self.mouse_up_count = 0
        self.mouse_click_count = 0
        self.mouse_wheel_count = 0
        self.virtual_desktop_refresh_count = 0

    @property
    def total_events(self) -> int:
        return (
            self.key_down_count
            + self.key_up_count
            + self.mouse_move_count
            + self.mouse_down_count
            + self.mouse_up_count
            + self.mouse_click_count
            + self.mouse_wheel_count
        )

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.key_down_count += 1

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.key_up_count += 1

    def mouse_move(self, x: int, y: int) -> None:
        self.mouse_move_count += 1

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.mouse_down_count += 1

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.mouse_up_count += 1

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.mouse_click_count += 1

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self.mouse_wheel_count += 1

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        self.virtual_desktop_refresh_count += 1
        return (0, 0, 1920, 1080)


def _configure_kernel32_process_times(kernel32: Any) -> None:
    """Configura restype/argtypes somente quando os símbolos são funções ctypes reais."""
    func_ptr_type = getattr(ctypes, "_FuncPtr", None)
    if func_ptr_type is None:
        return
    get_current_process = getattr(kernel32, "GetCurrentProcess", None)
    if isinstance(get_current_process, func_ptr_type):
        get_current_process.argtypes = []
        get_current_process.restype = wintypes.HANDLE
    get_process_times = getattr(kernel32, "GetProcessTimes", None)
    if isinstance(get_process_times, func_ptr_type):
        ft_ptr = ctypes.POINTER(wintypes.FILETIME)
        get_process_times.argtypes = [
            wintypes.HANDLE,
            ft_ptr,
            ft_ptr,
            ft_ptr,
            ft_ptr,
        ]
        get_process_times.restype = wintypes.BOOL


def _default_read_process_cpu_seconds() -> float | None:
    """Lê user + kernel CPU time via kernel32.GetProcessTimes; retorna None em falha."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        kernel32 = windll.kernel32
        _configure_kernel32_process_times(kernel32)
        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel_time = wintypes.FILETIME()
        user_time = wintypes.FILETIME()
        handle = kernel32.GetCurrentProcess()
        ok = kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        )
        if not ok:
            return None
        kernel_s = filetime_to_seconds(kernel_time.dwHighDateTime, kernel_time.dwLowDateTime)
        user_s = filetime_to_seconds(user_time.dwHighDateTime, user_time.dwLowDateTime)
        return kernel_s + user_s
    except (AttributeError, OSError, TypeError, ValueError):
        return None


class ProcessCpuSampler:
    """Mede consumo percentual de CPU do processo atual com GetProcessTimes."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.perf_counter,
        cpu_reader: Callable[[], float | None] | None = None,
        cpu_count: int | None = None,
    ) -> None:
        self._clock = clock
        self._cpu_reader = cpu_reader or _default_read_process_cpu_seconds
        raw_cores = os.cpu_count() if cpu_count is None else cpu_count
        self._cpu_count = max(1, int(raw_cores or 1))
        self._wall_start: float | None = None
        self._cpu_start: float | None = None
        self.delta_wall_s = 0.0
        self.delta_cpu_s = 0.0
        self.cpu_pct_single_core = 0.0
        self.cpu_pct_total = 0.0
        self.api_ok = False

    def start(self) -> ProcessCpuSampler:
        self._wall_start = float(self._clock())
        self._cpu_start = self._cpu_reader()
        self.delta_wall_s = 0.0
        self.delta_cpu_s = 0.0
        self.cpu_pct_single_core = 0.0
        self.cpu_pct_total = 0.0
        self.api_ok = self._cpu_start is not None
        return self

    def stop(self) -> dict[str, float]:
        wall_end = float(self._clock())
        cpu_end = self._cpu_reader()
        if self._wall_start is None:
            self.delta_wall_s = 0.0
        else:
            self.delta_wall_s = max(0.0, wall_end - self._wall_start)

        if self._cpu_start is None or cpu_end is None:
            self.api_ok = False
            self.delta_cpu_s = 0.0
            self.cpu_pct_single_core = 0.0
            self.cpu_pct_total = 0.0
        else:
            self.api_ok = True
            self.delta_cpu_s = max(0.0, cpu_end - self._cpu_start)
            if self.delta_wall_s <= 0.0 or self.delta_cpu_s <= 0.0:
                self.cpu_pct_single_core = 0.0
                self.cpu_pct_total = 0.0
            else:
                self.cpu_pct_single_core = (self.delta_cpu_s / self.delta_wall_s) * 100.0
                self.cpu_pct_total = self.cpu_pct_single_core / float(self._cpu_count)

        return self.to_dict()

    def to_dict(self) -> dict[str, float]:
        return {
            "delta_wall_s": self.delta_wall_s,
            "delta_cpu_s": self.delta_cpu_s,
            "cpu_pct_single_core": self.cpu_pct_single_core,
            "cpu_pct_total": self.cpu_pct_total,
            "cpu_cores": float(self._cpu_count),
            "api_ok": 1.0 if self.api_ok else 0.0,
        }

    def __enter__(self) -> ProcessCpuSampler:
        return self.start()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()


def build_synthetic_document(
    event_count: int = DEFAULT_SCALE_EVENTS,
    *,
    seed: int = DEFAULT_SCALE_SEED,
) -> MacroDocument:
    """Gera um MacroDocument sintético e determinístico com teclado simultâneo e mouse."""
    rng = random.Random(seed)
    safe_total = max(0, int(event_count))
    kb_count = safe_total // 2
    mouse_count = safe_total - kb_count

    keyboard_actions: list[KeyboardAction] = []
    # Mantém a tecla W segurada por blocos longos para simular ações simultâneas reais.
    cursor_ms = 0
    for i in range(kb_count):
        if i % 25 == 0:
            vk, sc, name, ext = _SYNTH_KEYS[0]
            start_ms = cursor_ms
            duration_ms = 400
        else:
            vk, sc, name, ext = _SYNTH_KEYS[1 + ((i - 1) % (len(_SYNTH_KEYS) - 1))]
            start_ms = cursor_ms + rng.randint(0, 15)
            duration_ms = rng.randint(15, 120)
            cursor_ms += rng.randint(4, 24)
        keyboard_actions.append(
            KeyboardAction(
                id=f"kb_{i:05d}",
                vk_code=vk,
                scan_code=sc,
                extended=ext,
                key_name=name,
                start_ms=start_ms,
                duration_ms=duration_ms,
            )
        )

    mouse_events: list[MouseEvent] = []
    mouse_ms = 0
    x = 640
    y = 360
    buttons = ("left", "right", "middle")
    for i in range(mouse_count):
        mouse_ms += rng.randint(2, 18)
        mod = i % 10
        if mod == 7:
            ev_type = "down"
            btn: str | None = buttons[(i // 10) % len(buttons)]
            wheel = 0
        elif mod == 8:
            ev_type = "up"
            btn = buttons[(i // 10) % len(buttons)]
            wheel = 0
        elif mod == 9:
            ev_type = "wheel"
            btn = None
            wheel = 120 if (i % 20 == 9) else -120
        else:
            ev_type = "move"
            btn = None
            wheel = 0
            x = max(0, min(1920, x + rng.randint(-18, 18)))
            y = max(0, min(1080, y + rng.randint(-14, 14)))
        mouse_events.append(
            MouseEvent(
                id=f"ms_{i:05d}",
                event_type=ev_type,  # type: ignore[arg-type]
                timestamp_ms=mouse_ms,
                x=x,
                y=y,
                button=btn,  # type: ignore[arg-type]
                wheel_delta=wheel,
            )
        )

    return MacroDocument(
        name=f"benchmark_{safe_total}_seed_{seed}",
        keyboard_actions=keyboard_actions,
        mouse_events=mouse_events,
    )


def _run_timer_mode(
    *,
    interval_ms: float,
    iterations: int,
    spin_window_s: float,
) -> dict[str, Any]:
    interval_s = interval_ms / 1000.0
    abs_errors_ms: list[float] = []
    signed_errors_ms: list[float] = []
    sampler = ProcessCpuSampler()
    with HighResolutionTimer():
        sampler.start()
        t_start = time.perf_counter()
        target = t_start
        for _ in range(iterations):
            target += interval_s
            wait_until(target, spin_window_s=spin_window_s)
            now = time.perf_counter()
            err_ms = (now - target) * 1000.0
            signed_errors_ms.append(err_ms)
            abs_errors_ms.append(abs(err_ms))
        cpu = sampler.stop()
    return {
        "spin_window_s": spin_window_s,
        "iterations": iterations,
        "jitter_abs_ms": compute_percentiles(abs_errors_ms),
        "jitter_signed_ms": compute_percentiles(signed_errors_ms),
        "elapsed_s": cpu["delta_wall_s"],
        "cpu_pct_single_core": cpu["cpu_pct_single_core"],
        "cpu_pct_total": cpu["cpu_pct_total"],
    }


def benchmark_timer(*, quick: bool = False) -> dict[str, Any]:
    """Cenário 1: HighResolutionTimer + wait_until a 10 ms (spin_window_s=0.0 vs 0.003)."""
    interval_ms = 10.0
    iterations = 10 if quick else 100
    return {
        "interval_ms": interval_ms,
        "iterations": iterations,
        "modes": {
            "kernel_0ms": _run_timer_mode(
                interval_ms=interval_ms,
                iterations=iterations,
                spin_window_s=0.0,
            ),
            "hybrid_3ms": _run_timer_mode(
                interval_ms=interval_ms,
                iterations=iterations,
                spin_window_s=0.003,
            ),
        },
    }


def _run_autoclicker_mode(
    *,
    interval_ms: int,
    click_hold_ms: int,
    repeat_count: int,
) -> dict[str, Any]:
    backend = NullInputBackend()
    service = AutoClickerService(
        input_backend=backend,
        focus_checker=lambda _target: True,
        use_high_res_timer=True,
    )
    cfg = AutoClickerConfig(
        button="left",
        click_type="single",
        milliseconds=interval_ms,
        click_hold_ms=click_hold_ms,
        repeat_mode="count",
        repeat_count=repeat_count,
        position_mode="current",
        target_kind="mouse",
    )
    sampler = ProcessCpuSampler()
    sampler.start()
    clicks = service.run_blocking(cfg, target_window=TargetWindowConfig())
    cpu = sampler.stop()
    elapsed_s = cpu["delta_wall_s"]
    effective_cps = (float(clicks) / elapsed_s) if elapsed_s > 0.0 else 0.0
    return {
        "click_hold_ms": click_hold_ms,
        "clicks": clicks,
        "backend_mouse_clicks": backend.mouse_click_count,
        "backend_mouse_downs": backend.mouse_down_count,
        "backend_mouse_ups": backend.mouse_up_count,
        "elapsed_s": elapsed_s,
        "effective_cps": effective_cps,
        "cpu_pct_single_core": cpu["cpu_pct_single_core"],
        "cpu_pct_total": cpu["cpu_pct_total"],
    }


def benchmark_autoclicker(*, quick: bool = False) -> dict[str, Any]:
    """Cenário 2: AutoClickerService offline com NullInputBackend a 10 ms."""
    interval_ms = 10
    repeat_count = 12 if quick else 100
    return {
        "interval_ms": interval_ms,
        "modes": {
            "batch_hold_0ms": _run_autoclicker_mode(
                interval_ms=interval_ms,
                click_hold_ms=0,
                repeat_count=repeat_count,
            ),
            "hold_10ms": _run_autoclicker_mode(
                interval_ms=interval_ms,
                click_hold_ms=10,
                repeat_count=repeat_count,
            ),
        },
    }


def benchmark_scale(
    *,
    event_count: int = DEFAULT_SCALE_EVENTS,
    seed: int = DEFAULT_SCALE_SEED,
    no_gui: bool = False,
) -> dict[str, Any]:
    """Cenário 3: latência de build_schedule, TimelineTableModel e TimelineCanvasWidget com 10.000 eventos."""
    doc = build_synthetic_document(event_count=event_count, seed=seed)

    t0 = time.perf_counter()
    schedule = build_schedule(doc)
    build_schedule_ms = (time.perf_counter() - t0) * 1000.0

    result: dict[str, Any] = {
        "event_count": len(doc.keyboard_actions) + len(doc.mouse_events),
        "keyboard_actions": len(doc.keyboard_actions),
        "mouse_events": len(doc.mouse_events),
        "seed": seed,
        "build_schedule_ms": build_schedule_ms,
        "schedule_len": len(schedule),
        "gui_skipped": bool(no_gui),
        "timeline_model_set_items_ms": None,
        "timeline_canvas_set_items_and_repaint_ms": None,
    }

    if no_gui:
        return result

    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from macker.ui.timeline_canvas import TimelineCanvasWidget
        from macker.ui.timeline_model import TimelineTableModel
    except ImportError as exc:
        result["gui_skipped"] = True
        result["gui_skip_reason"] = f"PySide6 indisponível: {exc}"
        return result

    app = QApplication.instance()
    if app is None:
        app = QApplication(["macker-benchmark"])

    editor = MacroEditorService(doc)
    items = editor.get_timeline()
    total_ms = max(1, doc.total_duration_ms)

    model = TimelineTableModel()
    t1 = time.perf_counter()
    model.set_items(items, total_ms)
    result["timeline_model_set_items_ms"] = (time.perf_counter() - t1) * 1000.0

    canvas = TimelineCanvasWidget()
    canvas.resize(960, 420)
    t2 = time.perf_counter()
    canvas.set_items(items, total_ms)
    canvas.repaint()
    result["timeline_canvas_set_items_and_repaint_ms"] = (
        time.perf_counter() - t2
    ) * 1000.0
    canvas.close()
    canvas.deleteLater()
    model.deleteLater()
    return result


def collect_environment_metadata() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "cpu": platform.processor() or platform.machine() or "unknown",
        "cpu_cores": max(1, int(os.cpu_count() or 1)),
        "python": platform.python_version(),
        "macker_version": str(macker.__version__),
    }


def run_benchmarks(
    *,
    quick: bool = False,
    only: str = "all",
    no_gui: bool = False,
) -> dict[str, Any]:
    """Executa a suíte de benchmarks offline e retorna dicionário JSON-serializável."""
    valid_only = {"timer", "autoclicker", "scale", "all"}
    target = only.strip().lower()
    if target not in valid_only:
        raise ValueError(f"Opção --only inválida: {only!r} (esperado: {sorted(valid_only)})")

    return {
        "schema_version": 1,
        "quick": bool(quick),
        "offline": True,
        "input_backend": "NullInputBackend",
        "environment": collect_environment_metadata(),
        "timer": benchmark_timer(quick=quick) if target in ("timer", "all") else None,
        "autoclicker": (
            benchmark_autoclicker(quick=quick) if target in ("autoclicker", "all") else None
        ),
        "scale": (
            benchmark_scale(
                event_count=DEFAULT_SCALE_EVENTS,
                seed=DEFAULT_SCALE_SEED,
                no_gui=no_gui,
            )
            if target in ("scale", "all")
            else None
        ),
    }


def format_markdown_report(result: dict[str, Any]) -> str:
    """Formata o resultado dos benchmarks em Markdown pronto para documentação/README."""
    env = result.get("environment") or {}
    mode_label = "quick" if result.get("quick") else "full"
    lines = [
        f"## Benchmarks Macker v{env.get('macker_version', macker.__version__)} ({mode_label}, offline)",
        "",
        f"- **OS:** {env.get('os', 'unknown')}",
        f"- **CPU:** {env.get('cpu', 'unknown')} ({env.get('cpu_cores', 1)} cores)",
        f"- **Python:** {env.get('python', platform.python_version())}",
        f"- **Backend:** `{result.get('input_backend', 'NullInputBackend')}` (zero `SendInput` real)",
        "",
        "| Cenário | Modo | Métrica | Valor |",
        "| :--- | :--- | :--- | ---: |",
    ]

    timer = result.get("timer")
    if isinstance(timer, dict):
        modes = timer.get("modes") or {}
        for mode_key, label in (
            ("kernel_0ms", "Timer 10 ms (spin=0.0 ms)"),
            ("hybrid_3ms", "Timer 10 ms (spin=3.0 ms)"),
        ):
            data = modes.get(mode_key)
            if not isinstance(data, dict):
                continue
            jit = data.get("jitter_abs_ms") or {}
            lines.append(
                f"| Timer | {label} | jitter p50 / p95 / p99 (ms) | "
                f"{jit.get('p50', 0.0):.2f} / {jit.get('p95', 0.0):.2f} / {jit.get('p99', 0.0):.2f} |"
            )
            lines.append(
                f"| Timer | {label} | CPU (1-core / total) | "
                f"{data.get('cpu_pct_single_core', 0.0):.2f}% / {data.get('cpu_pct_total', 0.0):.2f}% |"
            )

    autoclicker = result.get("autoclicker")
    if isinstance(autoclicker, dict):
        modes = autoclicker.get("modes") or {}
        for mode_key, label in (
            ("batch_hold_0ms", "AutoClicker 10 ms (hold=0 ms)"),
            ("hold_10ms", "AutoClicker 10 ms (hold=10 ms)"),
        ):
            data = modes.get(mode_key)
            if not isinstance(data, dict):
                continue
            lines.append(
                f"| AutoClicker | {label} | CPS efetivo ({data.get('clicks', 0)} cliques) | "
                f"{data.get('effective_cps', 0.0):.1f} |"
            )
            lines.append(
                f"| AutoClicker | {label} | CPU (1-core / total) | "
                f"{data.get('cpu_pct_single_core', 0.0):.2f}% / {data.get('cpu_pct_total', 0.0):.2f}% |"
            )

    scale = result.get("scale")
    if isinstance(scale, dict):
        ev_n = scale.get("event_count", DEFAULT_SCALE_EVENTS)
        lines.append(
            f"| Escala ({ev_n} eventos) | `build_schedule()` | latência | "
            f"{scale.get('build_schedule_ms', 0.0):.2f} ms |"
        )
        if scale.get("gui_skipped"):
            lines.append(
                f"| Escala ({ev_n} eventos) | GUI offscreen | status | skipped |"
            )
        else:
            model_ms = scale.get("timeline_model_set_items_ms")
            canvas_ms = scale.get("timeline_canvas_set_items_and_repaint_ms")
            if isinstance(model_ms, (int, float)):
                lines.append(
                    f"| Escala ({ev_n} eventos) | `TimelineTableModel.set_items` | latência | "
                    f"{model_ms:.2f} ms |"
                )
            if isinstance(canvas_ms, (int, float)):
                lines.append(
                    f"| Escala ({ev_n} eventos) | `TimelineCanvasWidget.set_items + repaint` | latência | "
                    f"{canvas_ms:.2f} ms |"
                )

    return "\n".join(lines) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Suíte offline de benchmarks do Macker (Timer, AutoClicker e Escala 10k)."
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Execução rápida (< 3 s) preservando o mesmo schema JSON/Markdown.",
    )
    parser.add_argument(
        "--only",
        choices=("timer", "autoclicker", "scale", "all"),
        default="all",
        help="Seleciona qual cenário executar.",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Pula os benchmarks offscreen de TimelineTableModel e TimelineCanvasWidget.",
    )
    parser.add_argument(
        "--json",
        dest="json_path",
        type=Path,
        default=None,
        help="Grava o relatório JSON completo no caminho especificado.",
    )
    parser.add_argument(
        "--markdown",
        dest="markdown_path",
        type=Path,
        default=None,
        help="Grava o relatório Markdown no caminho especificado.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    result = run_benchmarks(quick=args.quick, only=args.only, no_gui=args.no_gui)
    markdown = format_markdown_report(result)

    if args.json_path is not None:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if args.markdown_path is not None:
        args.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_path.write_text(markdown, encoding="utf-8")

    print(markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
