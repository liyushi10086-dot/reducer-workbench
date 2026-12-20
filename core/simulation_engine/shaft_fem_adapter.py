"""Real SciPy/NumPy 1D Euler-Bernoulli Beam Finite Element Solver for gearbox shafts."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import scipy
from scipy import linalg

from core.simulation_engine.base import (
    SimulationAdapter,
    configure_simulation_plot_fonts,
    write_solver_record,
)


def _beam_element_stiffness(E: float, I: float, L: float) -> np.ndarray:
    """Return 4x4 Euler-Bernoulli beam element stiffness matrix."""
    c = E * I / (L ** 3)
    return c * np.array(
        [
            [12.0, 6.0 * L, -12.0, 6.0 * L],
            [6.0 * L, 4.0 * L * L, -6.0 * L, 2.0 * L * L],
            [-12.0, -6.0 * L, 12.0, -6.0 * L],
            [6.0 * L, 2.0 * L * L, -6.0 * L, 4.0 * L * L],
        ],
        dtype=float,
    )


def _default_three_shafts_from_spec(inputs: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract or construct default 3-shaft gearbox FEM definitions from engineering_data."""
    raw = inputs.model_dump() if hasattr(inputs, "model_dump") else dict(inputs)
    spec = raw.get("cad_spec") or raw.get("gearbox_cad_spec") or raw
    shafts_in = spec.get("shafts") or {}

    defaults = {
        "high_speed": {
            "name": "高速轴 (I轴)",
            "E_mpa": 206000.0,
            "allowable_stress_mpa": 220.0,
            "segments": [
                {"diameter": 28.0, "length": 52.0},
                {"diameter": 35.0, "length": 22.0},
                {"diameter": 42.0, "length": 65.0},
                {"diameter": 35.0, "length": 22.0},
            ],
            "bearings": [63.0, 150.0],
            "loads": [
                {"x": 106.0, "Fr": 950.0, "Ft": 2600.0, "gear_d": 58.0, "name": "高速级小齿轮"},
            ],
        },
        "intermediate": {
            "name": "中间轴 (II轴)",
            "E_mpa": 206000.0,
            "allowable_stress_mpa": 220.0,
            "segments": [
                {"diameter": 40.0, "length": 26.0},
                {"diameter": 48.0, "length": 62.0},
                {"diameter": 54.0, "length": 18.0},
                {"diameter": 50.0, "length": 75.0},
                {"diameter": 40.0, "length": 26.0},
            ],
            "bearings": [13.0, 194.0],
            "loads": [
                {"x": 57.0, "Fr": -950.0, "Ft": -2600.0, "gear_d": 192.0, "name": "高速级大齿轮"},
                {"x": 143.0, "Fr": 2100.0, "Ft": 5700.0, "gear_d": 84.0, "name": "低速级小齿轮"},
            ],
        },
        "low_speed": {
            "name": "低速轴 (III轴)",
            "E_mpa": 206000.0,
            "allowable_stress_mpa": 220.0,
            "segments": [
                {"diameter": 45.0, "length": 82.0},
                {"diameter": 50.0, "length": 36.0},
                {"diameter": 55.0, "length": 30.0},
                {"diameter": 62.0, "length": 24.0},
                {"diameter": 68.0, "length": 78.0},
                {"diameter": 76.0, "length": 18.0},
                {"diameter": 55.0, "length": 30.0},
            ],
            "bearings": [133.0, 283.0],
            "loads": [
                {"x": 211.0, "Fr": -2100.0, "Ft": -5700.0, "gear_d": 276.0, "name": "低速级大齿轮"},
            ],
        },
    }

    result: dict[str, dict[str, Any]] = {}
    if "shaft_I" in shafts_in:
        modules = raw["engineering_data"]["modules"]
        for index, key in enumerate(defaults, 1):
            suffix = "I" * index
            shaft = "shaft_" + suffix
            fields = modules["M12_shaft_loads_plots"]["summary"][shaft]
            torque = modules["M06_shaft_torques"]["summary"]["T_" + suffix + "_Nmm"]
            loads = []
            for h, v in zip(fields["loads_H"], fields["loads_V"], strict=True):
                if h[0] != v[0]:
                    raise ValueError("Unpaired shaft loads")
                matches = [g for g in spec["gears"].values()
                         if g["shaft"] == shaft and abs(g["x_center_mm"] - h[0]) < .01]
                gear_d = matches[0]["d"] if matches else 0.0
                load_name = shaft if matches else f"{shaft}_external"
                loads.append(dict(x=h[0], Ft=h[1], Fr=v[1], Mh=h[2], Mv=v[2],
                                  gear_d=gear_d, torque_nmm=torque, name=load_name))
            result[key] = dict(name=defaults[key]["name"], loads=loads,
                segments=[dict(length=a["length_mm"], diameter=a["diameter_mm"], x_start=a["x_start_mm"])
                          for a in shafts_in[shaft]["segments"]],
                bearings=[b["x_pos"] for b in spec["bearings"][shaft]])
        return result
    for key, default_cfg in defaults.items():
        if key in shafts_in and isinstance(shafts_in[key], dict):
            merged = dict(default_cfg)
            merged.update(shafts_in[key])
            result[key] = merged
        else:
            result[key] = default_cfg
    return result


class ShaftFEMAdapter(SimulationAdapter):
    """1D Euler-Bernoulli Beam FEM solver for stepped gearbox shafts."""

    solver_name = "SciPy-EulerBernoulli-ShaftFEM"
    solver_version = f"scipy-{scipy.__version__}"

    def prepare(self, inputs: dict[str, Any]) -> dict[str, Any]:
        shafts = _default_three_shafts_from_spec(inputs)
        output_dir = Path(inputs.get("output_dir", "generated/simulation/shaft_fem"))
        max_elem_len = float(inputs.get("max_elem_len_mm", 5.0))

        prepared_shafts: dict[str, dict[str, Any]] = {}
        for shaft_id, cfg in shafts.items():
            segments_raw = cfg["segments"]
            # Normalize segment x_start/x_end
            segments: list[dict[str, float]] = []
            cur_x = 0.0
            for seg in segments_raw:
                length = float(seg["length"])
                x0 = float(seg.get("x_start", cur_x))
                x1 = float(seg.get("x_end", x0 + length))
                segments.append({"diameter": float(seg["diameter"]), "x_start": x0, "x_end": x1, "length": length})
                cur_x = x1

            bearings = [float(b["x"] if isinstance(b, dict) else b) for b in cfg["bearings"]]
            loads = [
                {
                    "x": float(ld["x"]),
                    "Mh": float(ld.get("Mh", 0)), "Mv": float(ld.get("Mv", 0)),
                    "Fr": float(ld.get("Fr", 0.0)),
                    "Ft": float(ld.get("Ft", 0.0)),
                    "gear_d": float(ld.get("gear_d", 100.0)),
                    "torque_nmm": float(ld.get("torque_nmm", abs(float(ld.get("Ft", 0.0))) * float(ld.get("gear_d", 100.0)) * 0.5)),
                    "name": str(ld.get("name", "Gear")),
                }
                for ld in cfg.get("loads", [])
            ]

            # Build mesh nodes preserving segment boundaries, bearings, and load points
            critical_x = {segments[0]["x_start"], cur_x}
            for seg in segments:
                critical_x.add(round(seg["x_start"], 6))
                critical_x.add(round(seg["x_end"], 6))
            for bx in bearings:
                critical_x.add(round(bx, 6))
            for ld in loads:
                critical_x.add(round(ld["x"], 6))

            sorted_crit = sorted(critical_x)
            nodes_list: list[float] = [sorted_crit[0]]
            for i in range(len(sorted_crit) - 1):
                xa, xb = sorted_crit[i], sorted_crit[i + 1]
                span = xb - xa
                if span <= 1e-6:
                    continue
                n_sub = max(2, int(math.ceil(span / max_elem_len)))
                for k in range(1, n_sub + 1):
                    nodes_list.append(xa + span * k / n_sub)

            nodes = np.array(nodes_list, dtype=float)
            n_elem = len(nodes) - 1
            elem_d = np.zeros(n_elem, dtype=float)
            for e in range(n_elem):
                xm = 0.5 * (nodes[e] + nodes[e + 1])
                matched_d = segments[-1]["diameter"]
                for seg in segments:
                    if seg["x_start"] - 1e-6 <= xm <= seg["x_end"] + 1e-6:
                        matched_d = seg["diameter"]
                        break
                elem_d[e] = matched_d

            bearing_span = max(bearings) - min(bearings) if len(bearings) >= 2 else cur_x
            allowable_y = float(cfg.get("allowable_deflection_mm", max(0.05, 0.0003 * bearing_span)))

            prepared_shafts[shaft_id] = {
                "name": cfg.get("name", shaft_id),
                "E_mpa": float(cfg.get("E_mpa", 206000.0)),
                "allowable_stress_mpa": float(cfg.get("allowable_stress_mpa", 220.0)),
                "allowable_deflection_mm": allowable_y,
                "nodes": nodes,
                "elem_d": elem_d,
                "segments": segments,
                "bearings": bearings,
                "loads": loads,
            }

        return {
            "inputs": inputs.model_dump() if hasattr(inputs, "model_dump") else dict(inputs),
            "output_dir": str(output_dir),
            "max_elem_len_mm": max_elem_len,
            "shafts": prepared_shafts,
        }

    def _solve_single_shaft(self, shaft_model: dict[str, Any]) -> dict[str, Any]:
        nodes: np.ndarray = shaft_model["nodes"]
        elem_d: np.ndarray = shaft_model["elem_d"]
        E: float = shaft_model["E_mpa"]
        n_nodes = len(nodes)
        n_dof = 2 * n_nodes

        K = np.zeros((n_dof, n_dof), dtype=float)
        elem_I = np.pi * (elem_d ** 4) / 64.0
        for e in range(n_nodes - 1):
            L = float(nodes[e + 1] - nodes[e])
            ke = _beam_element_stiffness(E, float(elem_I[e]), L)
            idx = slice(2 * e, 2 * e + 4)
            K[idx, idx] += ke

        F_y = np.zeros(n_dof, dtype=float)
        F_z = np.zeros(n_dof, dtype=float)
        for ld in shaft_model["loads"]:
            node_idx = int(np.argmin(np.abs(nodes - ld["x"])))
            F_y[2 * node_idx + 1] += ld["Mv"]
            F_z[2 * node_idx + 1] += ld["Mh"]
            F_y[2 * node_idx] += ld["Fr"]
            F_z[2 * node_idx] += ld["Ft"]

        # Pin supports: w = 0 at bearing nodes
        fixed_dofs: list[int] = []
        for bx in shaft_model["bearings"]:
            b_idx = int(np.argmin(np.abs(nodes - bx)))
            fixed_dofs.append(2 * b_idx)
        fixed_set = sorted(set(fixed_dofs))
        free_dofs = [d for d in range(n_dof) if d not in fixed_set]

        K_ff = K[np.ix_(free_dofs, free_dofs)]
        u_y = np.zeros(n_dof, dtype=float)
        u_z = np.zeros(n_dof, dtype=float)
        u_y[free_dofs] = linalg.solve(K_ff, F_y[free_dofs], assume_a="sym")
        u_z[free_dofs] = linalg.solve(K_ff, F_z[free_dofs], assume_a="sym")

        w_y = u_y[0::2]
        theta_y = u_y[1::2]
        w_z = u_z[0::2]
        theta_z = u_z[1::2]

        deflection = np.sqrt(w_y ** 2 + w_z ** 2)
        slope = np.sqrt(theta_y ** 2 + theta_z ** 2)

        # Compute nodal bending moments from element end moments
        # Preserve the larger one-sided resultant at a concentrated couple.
        M_res = np.zeros(n_nodes)
        node_d = np.full(n_nodes, np.inf)
        for e, diameter in enumerate(elem_d):
            ke = _beam_element_stiffness(E, float(elem_I[e]), float(nodes[e+1]-nodes[e]))
            dofs = slice(2*e, 2*e+4)
            moments = np.hypot(ke @ u_y[dofs], ke @ u_z[dofs])[1::2]
            M_res[e:e+2] = np.maximum(M_res[e:e+2], moments)
            node_d[e:e+2] = np.minimum(node_d[e:e+2], diameter)

        # Torque distribution: max torque carried along loaded gear span
        max_torque = max((ld["torque_nmm"] for ld in shaft_model["loads"]), default=0.0)
        T_node = np.full(n_nodes, max_torque, dtype=float)

        sigma_b = 32.0 * M_res / (np.pi * (node_d ** 3))
        tau_t = 16.0 * T_node / (np.pi * (node_d ** 3))
        von_mises = np.sqrt(sigma_b ** 2 + 3.0 * (tau_t ** 2))

        y_max = float(np.max(deflection))
        sigma_max = float(np.max(von_mises))
        allowable_y = shaft_model["allowable_deflection_mm"]
        allowable_s = shaft_model["allowable_stress_mpa"]

        return {
            "name": shaft_model["name"],
            "x_mm": nodes.tolist(),
            "deflection_mm": deflection.tolist(),
            "slope_rad": slope.tolist(),
            "moment_nmm": M_res.tolist(),
            "von_mises_mpa": von_mises.tolist(),
            "y_max_mm": y_max,
            "theta_max_rad": float(np.max(slope)),
            "M_max_nmm": float(np.max(M_res)),
            "von_mises_max_mpa": sigma_max,
            "allowable_deflection_mm": allowable_y,
            "allowable_stress_mpa": allowable_s,
            "stiffness_passed": y_max <= allowable_y,
            "strength_passed": sigma_max <= allowable_s,
            "n_elements": n_nodes - 1,
            "n_dofs": n_dof,
            "bearings": shaft_model["bearings"],
            "loads": shaft_model["loads"],
        }

    def run(self, model: dict[str, Any]) -> dict[str, Any]:
        log: list[str] = []
        shaft_results: dict[str, dict[str, Any]] = {}
        for shaft_id, smodel in model["shafts"].items():
            res = self._solve_single_shaft(smodel)
            shaft_results[shaft_id] = res
            log.append(
                f"[{shaft_id}] elements={res['n_elements']}, y_max={res['y_max_mm']:.5f} mm "
                f"(limit {res['allowable_deflection_mm']:.4f} mm), "
                f"sigma_vM_max={res['von_mises_max_mpa']:.2f} MPa"
            )

        return {
            "model": model,
            "shaft_results": shaft_results,
            "execution_log": log,
            "converged": True,
            "executed_at": datetime.now(timezone.utc).isoformat(),
        }

    def collect_results(self, result: dict[str, Any]) -> dict[str, Any]:
        configure_simulation_plot_fonts()
        out_dir = Path(result["model"]["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        plot_files: list[str] = []
        summary: dict[str, Any] = {}

        for shaft_id, sres in result["shaft_results"].items():
            fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9.0, 6.5), sharex=True, dpi=200)
            x = np.array(sres["x_mm"])
            y = np.array(sres["deflection_mm"])
            vm = np.array(sres["von_mises_mpa"])

            ax1.plot(x, y, color="#1f77b4", linewidth=2.0, label="合成挠度 y(x)")
            ax1.axhline(sres["allowable_deflection_mm"], color="#d62728", linestyle="--", linewidth=1.2, label=f"许用挠度 [y]={sres['allowable_deflection_mm']:.4f} mm")
            for bx in sres["bearings"]:
                ax1.axvline(bx, color="#2ca02c", linestyle=":", linewidth=1.2, label="轴承支承" if bx == sres["bearings"][0] else "")
            ax1.set_ylabel("挠度 y (mm)")
            ax1.set_title(f"{sres['name']} - Euler-Bernoulli 有限元挠度与等效应力分析")
            ax1.grid(True, alpha=0.3)
            ax1.legend(loc="best", fontsize=8)

            ax2.plot(x, vm, color="#ff7f0e", linewidth=2.0, label="von Mises 等效应力")
            ax2.axhline(sres["allowable_stress_mpa"], color="#d62728", linestyle="--", linewidth=1.2, label=f"许用应力 [σ]={sres['allowable_stress_mpa']:.1f} MPa")
            ax2.set_xlabel("轴向位置 x (mm)")
            ax2.set_ylabel("von Mises 应力 (MPa)")
            ax2.grid(True, alpha=0.3)
            ax2.legend(loc="best", fontsize=8)

            fig.tight_layout()
            plot_path = out_dir / f"{shaft_id}_fem_deflection_stress.png"
            fig.savefig(str(plot_path), dpi=200)
            plt.close(fig)
            plot_files.append(str(plot_path))

            summary[shaft_id] = {
                "y_max_mm": round(sres["y_max_mm"], 6),
                "allowable_deflection_mm": round(sres["allowable_deflection_mm"], 6),
                "theta_max_rad": round(sres["theta_max_rad"], 6),
                "M_max_nmm": round(sres["M_max_nmm"], 2),
                "von_mises_max_mpa": round(sres["von_mises_max_mpa"], 2),
                "stiffness_passed": sres["stiffness_passed"],
                "strength_passed": sres["strength_passed"],
            }

        record_path = write_solver_record(
            out_dir / "solver_record.json",
            inputs=result["model"]["inputs"],
            solver_name=self.solver_name,
            solver_version=self.solver_version,
            mesh_params={"max_elem_len_mm": result["model"]["max_elem_len_mm"]},
            boundary_conditions={k: {"bearings_x_mm": v["bearings"]} for k, v in result["shaft_results"].items()},
            solver_settings={"element_type": "1D_Euler_Bernoulli_Beam", "E_mpa": 206000.0},
            execution_log=result["execution_log"],
            output_files=plot_files,
            summary=summary,
            converged=result["converged"],
            executed_at=result["executed_at"],
        )

        return {
            "summary": summary,
            "shaft_results": result["shaft_results"],
            "plot_files": plot_files,
            "solver_record_path": str(record_path),
            "converged": result["converged"],
        }

    def validate(self, result: dict[str, Any]) -> dict[str, Any]:
        collected = result if "summary" in result else self.collect_results(result)
        checks: dict[str, bool] = {}
        for shaft_id, stats in collected["summary"].items():
            checks[f"{shaft_id}_finite"] = (
                math.isfinite(stats["y_max_mm"]) and math.isfinite(stats["von_mises_max_mpa"])
            )
            checks[f"{shaft_id}_stiffness"] = bool(stats["stiffness_passed"])
            checks[f"{shaft_id}_strength"] = bool(stats["strength_passed"])
        passed = bool(collected["converged"]) and all(checks.values())
        return {
            "passed": passed,
            "checks": checks,
            "summary": collected["summary"],
            "solver_record_path": collected["solver_record_path"],
            "plot_files": collected["plot_files"],
        }
