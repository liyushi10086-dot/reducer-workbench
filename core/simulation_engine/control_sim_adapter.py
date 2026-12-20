"""Real SciPy Control Systems Adapter (PID closed-loop step response & Bode analysis)."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import scipy
from scipy import signal

from core.simulation_engine.base import (
    SimulationAdapter,
    configure_simulation_plot_fonts,
    write_solver_record,
)


def _poly_mul(a: list[float], b: list[float]) -> np.ndarray:
    return np.polymul(np.asarray(a, dtype=float), np.asarray(b, dtype=float))


def _poly_add(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.polyadd(a, b)


class ControlSimAdapter(SimulationAdapter):
    """SciPy-based PID closed-loop step response and Bode frequency-domain analyzer."""

    solver_name = "SciPy-Signal-ControlSim"
    solver_version = f"scipy-{scipy.__version__}"

    def prepare(self, inputs: dict[str, Any]) -> dict[str, Any]:
        plant = inputs.get("plant") or {}
        pid = inputs.get("pid") or {}
        sim = inputs.get("simulation") or {}

        plant_gain = float(plant.get("gain", 1.2))
        tau1 = float(plant.get("tau1_s", 4.0))
        tau2 = float(plant.get("tau2_s", 0.5))

        kp = float(pid.get("kp", 2.5))
        ki = float(pid.get("ki", 0.8))
        kd = float(pid.get("kd", 0.4))

        t_end = float(sim.get("t_end_s", 25.0))
        n_points = int(sim.get("n_points", 1000))
        output_dir = str(inputs.get("output_dir", "generated/simulation/control_sim"))

        # Plant Gp(s) = K / ((tau1*s + 1)*(tau2*s + 1))
        gp_num = np.array([plant_gain], dtype=float)
        gp_den = _poly_mul([tau1, 1.0], [tau2, 1.0]) if tau2 > 0.0 else np.array([tau1, 1.0], dtype=float)

        # PID Gc(s) = (kd*s^2 + kp*s + ki) / s
        gc_num = np.array([kd, kp, ki], dtype=float)
        gc_den = np.array([1.0, 0.0], dtype=float)

        open_num = np.polymul(gc_num, gp_num)
        open_den = np.polymul(gc_den, gp_den)

        cl_num = open_num
        cl_den = _poly_add(open_den, open_num)

        return {
            "inputs": dict(inputs),
            "output_dir": output_dir,
            "plant": {"gain": plant_gain, "tau1_s": tau1, "tau2_s": tau2},
            "pid": {"kp": kp, "ki": ki, "kd": kd},
            "t_end_s": t_end,
            "n_points": n_points,
            "open_num": open_num,
            "open_den": open_den,
            "cl_num": cl_num,
            "cl_den": cl_den,
            "max_overshoot_pct": float(inputs.get("max_overshoot_pct", 25.0)),
        }

    def run(self, model: dict[str, Any]) -> dict[str, Any]:
        sys_cl = signal.TransferFunction(model["cl_num"], model["cl_den"])
        sys_ol = signal.TransferFunction(model["open_num"], model["open_den"])

        poles = np.roots(model["cl_den"])
        stable = bool(np.all(np.real(poles) < 0.0))

        t_grid = np.linspace(0.0, model["t_end_s"], model["n_points"])
        t_out, y_out = signal.step(sys_cl, T=t_grid)

        w_grid = np.logspace(-2, 2, 500)
        w_out, mag_db, phase_deg = signal.bode(sys_ol, w=w_grid)

        y_final = float(y_out[-1])
        y_peak = float(np.max(y_out))
        overshoot_pct = max(0.0, (y_peak - y_final) / max(abs(y_final), 1e-9) * 100.0) if abs(y_final) > 1e-9 else 0.0

        # Settling time (2% band around final value)
        tol = 0.02 * max(abs(y_final), 1e-6)
        outside = np.where(np.abs(y_out - y_final) > tol)[0]
        settling_time_s = float(t_out[outside[-1]]) if len(outside) > 0 and outside[-1] < len(t_out) - 1 else float(t_out[-1])

        # Rise time (10% to 90%)
        idx_10 = np.where(y_out >= 0.1 * y_final)[0]
        idx_90 = np.where(y_out >= 0.9 * y_final)[0]
        rise_time_s = float(t_out[idx_90[0]] - t_out[idx_10[0]]) if len(idx_10) > 0 and len(idx_90) > 0 else float("nan")

        steady_state_error = abs(1.0 - y_final)

        log = [
            f"Closed-loop poles max real part: {float(np.max(np.real(poles))):.5f} (stable={stable})",
            f"Overshoot: {overshoot_pct:.2f}%, Settling time (2%): {settling_time_s:.3f} s, Rise time: {rise_time_s:.3f} s",
            f"Steady-state error: {steady_state_error:.5f}",
        ]

        return {
            "model": model,
            "t_s": t_out.tolist(),
            "y_step": y_out.tolist(),
            "w_rad_s": w_out.tolist(),
            "mag_db": mag_db.tolist(),
            "phase_deg": phase_deg.tolist(),
            "stable": stable,
            "metrics": {
                "overshoot_pct": round(overshoot_pct, 3),
                "settling_time_s": round(settling_time_s, 4),
                "rise_time_s": round(rise_time_s, 4) if math.isfinite(rise_time_s) else None,
                "steady_state_value": round(y_final, 5),
                "steady_state_error": round(steady_state_error, 5),
                "stable": stable,
            },
            "execution_log": log,
            "converged": stable and bool(np.all(np.isfinite(y_out))),
            "executed_at": datetime.now(timezone.utc).isoformat(),
        }

    def collect_results(self, result: dict[str, Any]) -> dict[str, Any]:
        configure_simulation_plot_fonts()
        out_dir = Path(result["model"]["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)

        # 1. Step response plot
        fig1, ax1 = plt.subplots(figsize=(8.5, 4.8), dpi=200)
        ax1.plot(result["t_s"], result["y_step"], color="#1f77b4", linewidth=2.0, label="闭环阶跃响应 y(t)")
        ax1.axhline(1.0, color="#2ca02c", linestyle="--", linewidth=1.2, label="目标设定值 r=1.0")
        m = result["metrics"]
        ax1.set_title(f"PID 闭环阶跃响应 (超调量={m['overshoot_pct']:.2f}%, 调节时间={m['settling_time_s']:.2f}s)")
        ax1.set_xlabel("时间 t (s)")
        ax1.set_ylabel("系统输出 y(t)")
        ax1.grid(True, alpha=0.3)
        ax1.legend(loc="best")
        fig1.tight_layout()
        step_plot = out_dir / "control_pid_step_response.png"
        fig1.savefig(str(step_plot), dpi=200)
        plt.close(fig1)

        # 2. Bode plot
        fig2, (ax_m, ax_p) = plt.subplots(2, 1, figsize=(8.5, 6.0), sharex=True, dpi=200)
        ax_m.semilogx(result["w_rad_s"], result["mag_db"], color="#1f77b4", linewidth=1.8)
        ax_m.axhline(0.0, color="#d62728", linestyle="--", linewidth=1.0)
        ax_m.set_ylabel("幅值 (dB)")
        ax_m.set_title("开环系统 Bode 频率响应图")
        ax_m.grid(True, which="both", alpha=0.3)

        ax_p.semilogx(result["w_rad_s"], result["phase_deg"], color="#ff7f0e", linewidth=1.8)
        ax_p.axhline(-180.0, color="#d62728", linestyle="--", linewidth=1.0)
        ax_p.set_xlabel("角频率 ω (rad/s)")
        ax_p.set_ylabel("相角 (°)")
        ax_p.grid(True, which="both", alpha=0.3)
        fig2.tight_layout()
        bode_plot = out_dir / "control_pid_bode.png"
        fig2.savefig(str(bode_plot), dpi=200)
        plt.close(fig2)

        plot_files = [str(step_plot), str(bode_plot)]
        record_path = write_solver_record(
            out_dir / "solver_record.json",
            inputs=result["model"]["inputs"],
            solver_name=self.solver_name,
            solver_version=self.solver_version,
            mesh_params={"n_points": result["model"]["n_points"], "t_end_s": result["model"]["t_end_s"]},
            boundary_conditions={"step_reference": 1.0, "pid": result["model"]["pid"]},
            solver_settings={"plant": result["model"]["plant"]},
            execution_log=result["execution_log"],
            output_files=plot_files,
            summary=result["metrics"],
            converged=result["converged"],
            executed_at=result["executed_at"],
        )

        return {
            "summary": result["metrics"],
            "plot_files": plot_files,
            "solver_record_path": str(record_path),
            "converged": result["converged"],
            "max_overshoot_pct": result["model"]["max_overshoot_pct"],
        }

    def validate(self, result: dict[str, Any]) -> dict[str, Any]:
        collected = result if "summary" in result else self.collect_results(result)
        m = collected["summary"]
        checks = {
            "stable": bool(m["stable"]),
            "converged": bool(collected["converged"]),
            "overshoot_within_limit": m["overshoot_pct"] <= collected.get("max_overshoot_pct", 25.0),
            "steady_state_error_small": m["steady_state_error"] <= 0.05,
        }
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "summary": m,
            "plot_files": collected["plot_files"],
            "solver_record_path": collected["solver_record_path"],
        }
