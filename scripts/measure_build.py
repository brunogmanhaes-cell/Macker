"""Mede tamanho dos artefatos de build (MB) e latência cold/warm de startup do Macker."""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC_DIR = _REPO_ROOT / "src"
_DEFAULT_TIMEOUT_S = 20.0
_BYTES_PER_MB = 1024.0 * 1024.0
_SETUP_VER_RE = re.compile(r"^macker-setup-v(\d+)\.(\d+)\.(\d+)-win64\.exe$", re.IGNORECASE)
_PORTABLE_VER_RE = re.compile(r"^macker-portable-v(\d+)\.(\d+)\.(\d+)-win64\.zip$", re.IGNORECASE)


def measure_dir_size_bytes(path: Path) -> int:
    """Soma recursivamente os bytes dos arquivos dentro de `path` (retorna 0 se ausente)."""
    target = Path(path)
    if not target.exists():
        return 0
    if target.is_file():
        try:
            return int(target.stat().st_size)
        except OSError:
            return 0

    total = 0
    for root, _dirs, files in os.walk(target):
        for name in files:
            file_path = os.path.join(root, name)
            try:
                if not os.path.islink(file_path):
                    total += os.path.getsize(file_path)
            except OSError:
                continue
    return total


def _bytes_to_mb(size_bytes: int) -> float:
    return round(float(max(0, size_bytes)) / _BYTES_PER_MB, 2)


def _read_pyproject_version() -> str | None:
    pyproject = _REPO_ROOT / "pyproject.toml"
    if not pyproject.is_file():
        return None
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        ver = str(data.get("project", {}).get("version", "")).strip()
        return ver or None
    except (OSError, ValueError):
        return None


def _pick_best_versioned_artifact(
    candidates: list[tuple[tuple[int, int, int], str, Path]],
    preferred_version: str | None,
) -> Path | None:
    if not candidates:
        return None
    if preferred_version:
        pref = preferred_version.lstrip("vV")
        for _ver_tuple, ver_str, path in candidates:
            if ver_str == pref:
                return path
    candidates.sort(key=lambda item: (item[0], item[2].name.lower()))
    return candidates[-1][2]


def _discover_dist_artifacts(
    dist_dir: Path,
    *,
    preferred_version: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Coleta tamanhos de pastas e pacotes de release encontrados em `dist_dir`."""
    artifacts: dict[str, dict[str, Any]] = {}
    if not dist_dir.exists():
        return artifacts

    if preferred_version is None:
        preferred_version = _read_pyproject_version()

    selected_bytes = 0
    onedir = dist_dir / "Macker"
    if onedir.is_dir():
        size_b = measure_dir_size_bytes(onedir)
        selected_bytes += size_b
        artifacts["onedir"] = {
            "path": str(onedir),
            "bytes": size_b,
            "mb": _bytes_to_mb(size_b),
        }

    setup_candidates: list[tuple[tuple[int, int, int], str, Path]] = []
    setup_fallback: list[Path] = []
    portable_candidates: list[tuple[tuple[int, int, int], str, Path]] = []
    portable_fallback: list[Path] = []

    for entry in sorted(dist_dir.iterdir()):
        if not entry.is_file():
            continue
        lname = entry.name.lower()
        m_setup = _SETUP_VER_RE.match(entry.name)
        if m_setup is not None:
            tup = (int(m_setup.group(1)), int(m_setup.group(2)), int(m_setup.group(3)))
            setup_candidates.append((tup, f"{tup[0]}.{tup[1]}.{tup[2]}", entry))
        elif lname.startswith("macker-setup-") and lname.endswith(".exe"):
            setup_fallback.append(entry)

        m_port = _PORTABLE_VER_RE.match(entry.name)
        if m_port is not None:
            tup = (int(m_port.group(1)), int(m_port.group(2)), int(m_port.group(3)))
            portable_candidates.append((tup, f"{tup[0]}.{tup[1]}.{tup[2]}", entry))
        elif lname.startswith("macker-portable-") and lname.endswith(".zip"):
            portable_fallback.append(entry)

    setup_pick = _pick_best_versioned_artifact(setup_candidates, preferred_version)
    if setup_pick is None and setup_fallback:
        setup_pick = setup_fallback[-1]
    if setup_pick is not None:
        size_b = measure_dir_size_bytes(setup_pick)
        selected_bytes += size_b
        artifacts["setup_exe"] = {
            "path": str(setup_pick),
            "bytes": size_b,
            "mb": _bytes_to_mb(size_b),
        }

    portable_pick = _pick_best_versioned_artifact(portable_candidates, preferred_version)
    if portable_pick is None and portable_fallback:
        portable_pick = portable_fallback[-1]
    if portable_pick is not None:
        size_b = measure_dir_size_bytes(portable_pick)
        selected_bytes += size_b
        artifacts["portable_zip"] = {
            "path": str(portable_pick),
            "bytes": size_b,
            "mb": _bytes_to_mb(size_b),
        }

    all_files_b = measure_dir_size_bytes(dist_dir)
    artifacts["dist_total"] = {
        "path": str(dist_dir),
        "bytes": selected_bytes if selected_bytes > 0 else all_files_b,
        "mb": _bytes_to_mb(selected_bytes if selected_bytes > 0 else all_files_b),
        "all_files_bytes": all_files_b,
        "all_files_mb": _bytes_to_mb(all_files_b),
    }
    return artifacts


def measure_startup_runs(
    *,
    exe: Path | None = None,
    runs: int = 5,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Executa N rodadas com --benchmark-startup separando cold_ms e warm_median_ms."""
    safe_runs = max(1, int(runs))
    cmd = (
        [str(exe)]
        if exe is not None
        else [sys.executable, "-m", "macker.main"]
    )

    env = os.environ.copy()
    if exe is None:
        existing_py = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{_SRC_DIR}{os.pathsep}{existing_py}" if existing_py else str(_SRC_DIR)
        )

    samples_ms: list[float] = []
    version = ""
    frozen = False

    with tempfile.TemporaryDirectory(prefix="macker_startup_bench_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for idx in range(safe_runs):
            out_json = tmp_root / f"run_{idx}.json"
            run_env = env.copy()
            run_env["APPDATA"] = str(tmp_root / f"appdata_{idx}")
            run_env["MACKER_BENCHMARK_DATA_DIR"] = str(tmp_root / f"bench_data_{idx}")
            proc = subprocess.run(
                [*cmd, "--benchmark-startup", "--benchmark-output", str(out_json)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                env=run_env,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"Startup benchmark falhou na rodada {idx + 1} "
                    f"(exit={proc.returncode}): {proc.stderr.strip()}"
                )
            if not out_json.is_file():
                raise RuntimeError(
                    f"Startup benchmark não gravou JSON em {out_json} na rodada {idx + 1}"
                )
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            samples_ms.append(float(payload["startup_ms"]))
            if not version and isinstance(payload.get("version"), str):
                version = payload["version"]
            frozen = bool(payload.get("frozen", frozen))

    cold_ms = samples_ms[0]
    warm_samples = samples_ms[1:]
    warm_median_ms = statistics.median(warm_samples) if warm_samples else None

    return {
        "command": cmd,
        "runs": safe_runs,
        "version": version,
        "frozen": frozen,
        "samples_ms": samples_ms,
        "cold_ms": cold_ms,
        "warm_median_ms": warm_median_ms,
    }


def format_build_markdown(report: dict[str, Any]) -> str:
    """Formata relatório de tamanho de build e startup em tabela Markdown."""
    lines = [
        "## Medição de Build e Startup do Macker",
        "",
    ]

    artifacts = report.get("artifacts")
    if isinstance(artifacts, dict) and artifacts:
        lines.extend(
            [
                "### Tamanhos de Artefatos",
                "",
                "| Artefato | Tamanho (MB) | Bytes |",
                "| :--- | ---: | ---: |",
            ]
        )
        labels = {
            "onedir": "Bundle `--onedir` (`Macker/`)",
            "setup_exe": "Instalador (`Macker-Setup-*-win64.exe`)",
            "portable_zip": "Portátil (`Macker-Portable-*-win64.zip`)",
            "dist_total": "Total do diretório `--dist-dir`",
        }
        for key, item in artifacts.items():
            if not isinstance(item, dict):
                continue
            label = labels.get(key, key)
            mb_val = float(item.get("mb", 0.0))
            bytes_val = int(item.get("bytes", 0))
            lines.append(f"| {label} | {mb_val:.2f} MB | {bytes_val} |")
        lines.append("")

    startup = report.get("startup")
    if isinstance(startup, dict):
        cold_ms = startup.get("cold_ms")
        warm_ms = startup.get("warm_median_ms")
        runs = int(startup.get("runs", 0))
        target = " ".join(str(p) for p in (startup.get("command") or []))
        cold_txt = f"{float(cold_ms):.2f} ms" if isinstance(cold_ms, (int, float)) else "—"
        warm_txt = f"{float(warm_ms):.2f} ms" if isinstance(warm_ms, (int, float)) else "—"
        lines.extend(
            [
                "### Latência de Startup",
                "",
                f"- **Alvo:** `{target}`",
                f"- **Rodadas:** {runs}",
                "",
                "| Métrica | Valor |",
                "| :--- | ---: |",
                f"| Cold boot (1ª execução) | {cold_txt} |",
                f"| Warm boot (mediana das restantes) | {warm_txt} |",
                "",
            ]
        )

    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mede tamanho de artefatos e startup cold/warm do Macker."
    )
    parser.add_argument(
        "--exe",
        type=Path,
        default=None,
        help="Executável alvo (padrão: executa `python -m macker.main`).",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=None,
        help="Diretório de distribuição para medir tamanhos de artefatos.",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=5,
        help="Número de execuções para medição de startup (padrão: 5).",
    )
    parser.add_argument(
        "--json",
        dest="json_path",
        type=Path,
        default=None,
        help="Caminho de saída para o relatório JSON.",
    )
    parser.add_argument(
        "--markdown",
        dest="markdown_path",
        type=Path,
        default=None,
        help="Caminho de saída para o relatório Markdown.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    artifacts = (
        _discover_dist_artifacts(args.dist_dir) if args.dist_dir is not None else {}
    )
    startup = measure_startup_runs(exe=args.exe, runs=args.runs)
    report: dict[str, Any] = {
        "schema_version": 1,
        "artifacts": artifacts,
        "startup": startup,
    }
    markdown = format_build_markdown(report)

    if args.json_path is not None:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if args.markdown_path is not None:
        args.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_path.write_text(markdown, encoding="utf-8")

    print(markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
