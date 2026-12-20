"""Base SimulationAdapter interface and solver_record.json provenance writer."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

CHINESE_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\msyh.ttc"),
)

_PROXY_ENV_VARS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)


def build_offline_env() -> dict[str, str]:
    """Return a subprocess environment with proxy vars stripped and offline flag set."""
    env = dict(os.environ)
    for var in _PROXY_ENV_VARS:
        env.pop(var, None)
    env["AUTOLAB_ENGINEERING_OFFLINE"] = "1"
    return env


def configure_simulation_plot_fonts() -> None:
    """Configure matplotlib to render Chinese labels cleanly in simulation plots."""
    for font_path in CHINESE_FONT_CANDIDATES:
        if font_path.exists():
            try:
                font_manager.fontManager.addfont(str(font_path))
            except Exception:
                continue
    plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


class SimulationAdapter:
    """Abstract base interface for all engineering simulation adapters."""

    solver_name: str = "BaseSimulationAdapter"
    solver_version: str = "1.0.0"

    def prepare(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """Prepare solver model/deck from engineering inputs."""
        raise NotImplementedError

    def run(self, model: dict[str, Any]) -> dict[str, Any]:
        """Execute the prepared simulation model."""
        raise NotImplementedError

    def collect_results(self, result: dict[str, Any]) -> dict[str, Any]:
        """Extract structured engineering metrics and plots from raw solver output."""
        raise NotImplementedError

    def validate(self, result: dict[str, Any]) -> dict[str, Any]:
        """Validate convergence, physical sanity, and engineering limits."""
        raise NotImplementedError


def write_solver_record(
    output_path: str | Path,
    *,
    inputs: dict[str, Any],
    solver_name: str,
    solver_version: str,
    mesh_params: dict[str, Any],
    boundary_conditions: dict[str, Any],
    solver_settings: dict[str, Any],
    execution_log: list[str] | str,
    output_files: list[str],
    summary: dict[str, Any],
    converged: bool,
    offline_mode: bool = True,
    executed_at: str | None = None,
) -> Path:
    """Write standardized solver_record.json provenance file."""
    record = {
        "inputs": inputs,
        "solver_name": solver_name,
        "solver_version": solver_version,
        "mesh_params": mesh_params,
        "boundary_conditions": boundary_conditions,
        "solver_settings": solver_settings,
        "execution_log": execution_log if isinstance(execution_log, list) else [str(execution_log)],
        "output_files": [str(p) for p in output_files],
        "summary": summary,
        "converged": bool(converged),
        "offline_mode": bool(offline_mode),
        "executed_at": executed_at or datetime.now(timezone.utc).isoformat(),
    }
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
