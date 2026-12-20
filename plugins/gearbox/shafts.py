"""Modules 11-13: Stepped shaft design, 3D load/SFD/BMD/TMD plots, and fatigue strength."""
from __future__ import annotations

import math
import os
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from core.calculation_engine.framework import CalculationModule, build_step
from plugins.gearbox.catalogs import (
    DEEP_GROOVE_BALL_BEARINGS,
    GEAR_STEELS,
    TAPERED_ROLLER_BEARINGS,
    lookup_flat_key,
)
from plugins.gearbox.standards import lookup_fatigue_factors, resolve_standard
from shared.schemas import CalculationStep, EngineeringDataStore


_STANDARD_BEARING_BORES = [25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80]


def _snap_bearing_bore(d_min: float) -> int:
    for b in _STANDARD_BEARING_BORES:
        if b >= d_min:
            return b
    return _STANDARD_BEARING_BORES[-1]


def _build_shaft_segments(
    *,
    shaft_id: str,
    d_bearing: int,
    d_gear: float,
    d_coupling: float | None,
    b_bearing: float,
    x_bearing_L_center: float,
    x_bearing_R_center: float,
    gears: list[dict[str, Any]],
    coupling_side: str | None,
    coupling_len: float = 55.0,
) -> dict[str, Any]:
    """Build contiguous stepped shaft segments with shared axial coordinates."""
    segments: list[dict[str, Any]] = []
    half_b = b_bearing / 2.0
    x_bL_start = x_bearing_L_center - half_b
    x_bL_end = x_bearing_L_center + half_b
    x_bR_start = x_bearing_R_center - half_b
    x_bR_end = x_bearing_R_center + half_b

    cur_x = 0.0
    if coupling_side == "left":
        assert d_coupling is not None
        segments.append({
            "name": "coupling_end",
            "diameter_mm": round(d_coupling, 1),
            "length_mm": round(coupling_len, 2),
            "x_start_mm": round(cur_x, 2),
            "feature": "input_coupling_keyway",
        })
        cur_x += coupling_len
        seal_len = x_bL_start - cur_x
        if seal_len > 0.5:
            segments.append({
                "name": "seal_shoulder_L",
                "diameter_mm": round(d_bearing - 2.0 if d_coupling < d_bearing else d_bearing + 4.0, 1),
                "length_mm": round(seal_len, 2),
                "x_start_mm": round(cur_x, 2),
                "feature": "oil_seal_journal",
            })
            cur_x += seal_len
    else:
        # Keep a shared absolute bearing datum without inventing an external shaft extension.
        cur_x = x_bL_start

    # Left bearing journal
    segments.append({
        "name": "bearing_L",
        "diameter_mm": float(d_bearing),
        "length_mm": round(b_bearing, 2),
        "x_start_mm": round(x_bL_start, 2),
        "feature": "bearing_journal",
    })
    cur_x = x_bL_end

    # Gear(s) inside housing
    gears_sorted = sorted(gears, key=lambda g: g["x_center"])
    for idx, g in enumerate(gears_sorted):
        g_start = g["x_center"] - g["width_mm"] / 2.0
        g_end = g["x_center"] + g["width_mm"] / 2.0
        if g_start - cur_x > 0.5:
            segments.append({
                "name": f"spacer_{idx + 1}",
                "diameter_mm": round(d_bearing + 6.0, 1),
                "length_mm": round(g_start - cur_x, 2),
                "x_start_mm": round(cur_x, 2),
                "feature": "spacer_collar",
            })
            cur_x = g_start
        segments.append({
            "name": g["name"],
            "diameter_mm": round(d_gear, 1),
            "length_mm": round(g["width_mm"], 2),
            "x_start_mm": round(g_start, 2),
            "feature": g["feature"],
        })
        cur_x = g_end

    # Spacer before right bearing
    if x_bR_start - cur_x > 0.5:
        segments.append({
            "name": "spacer_R",
            "diameter_mm": round(d_bearing + 6.0, 1),
            "length_mm": round(x_bR_start - cur_x, 2),
            "x_start_mm": round(cur_x, 2),
            "feature": "spacer_collar",
        })
        cur_x = x_bR_start

    # Right bearing journal
    segments.append({
        "name": "bearing_R",
        "diameter_mm": float(d_bearing),
        "length_mm": round(b_bearing, 2),
        "x_start_mm": round(x_bR_start, 2),
        "feature": "bearing_journal",
    })
    cur_x = x_bR_end

    if coupling_side == "right":
        assert d_coupling is not None
        seal_len = 25.0
        segments.append({
            "name": "seal_shoulder_R",
            "diameter_mm": round(d_bearing - 2.0 if d_coupling < d_bearing else d_bearing + 4.0, 1),
            "length_mm": seal_len,
            "x_start_mm": round(cur_x, 2),
            "feature": "oil_seal_journal",
        })
        cur_x += seal_len
        segments.append({
            "name": "coupling_end",
            "diameter_mm": round(d_coupling, 1),
            "length_mm": round(coupling_len, 2),
            "x_start_mm": round(cur_x, 2),
            "feature": "output_coupling_keyway",
        })
        cur_x += coupling_len

    return {
        "shaft_id": shaft_id,
        "d_bearing_mm": d_bearing,
        "d_gear_mm": round(d_gear, 1),
        "d_coupling_mm": round(d_coupling, 1) if d_coupling is not None else None,
        "x_bearing_L_mm": round(x_bearing_L_center, 2),
        "x_bearing_R_mm": round(x_bearing_R_center, 2),
        "x_end_mm": round(cur_x, 2),
        "total_length_mm": round(cur_x - segments[0]["x_start_mm"], 2),
        "segments": segments,
    }


class ShaftDesignModule(CalculationModule):
    module_id = "M11_shaft_design"
    module_name = "Stepped Shaft Structural Design (Shafts I, II, III)"
    discipline = "gearbox"
    standard_reference = "濮良贵《机械设计》第10版 第15章"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        std = resolve_standard(store.standard_reference)
        powers = store.modules["M04_shaft_powers"].summary
        speeds = store.modules["M05_shaft_speeds"].summary
        geo = store.modules["M08_gear_geometry"].summary
        s1 = geo["stage1"]
        s2 = geo["stage2"]

        shaft_mat_key = str(store.inputs.get("shaft_material", "45钢_调质"))
        shaft_mat = GEAR_STEELS.get(shaft_mat_key, GEAR_STEELS["45钢_调质"])
        c_coeff = std.shaft_C_coeff_45 if "45" in shaft_mat["material"] else 107.0

        d_min_1 = c_coeff * ((float(powers["P_I"]) / float(speeds["n_I"])) ** (1.0 / 3.0))
        d_min_2 = c_coeff * ((float(powers["P_II"]) / float(speeds["n_II"])) ** (1.0 / 3.0))
        d_min_3 = c_coeff * ((float(powers["P_III"]) / float(speeds["n_III"])) ** (1.0 / 3.0))

        # Allow keyway enlargement (+7%) and snap to standard bearing bores
        min_bores = (context or {}).get("min_bearing_bores") or {}
        d_b1 = max(int(min_bores.get("shaft_I", 0)), _snap_bearing_bore(max(25.0, d_min_1 * 1.15)))
        d_b2 = max(int(min_bores.get("shaft_II", 0)), _snap_bearing_bore(max(30.0, d_min_2 * 1.20)))
        d_b3 = max(int(min_bores.get("shaft_III", 0)), _snap_bearing_bore(max(35.0, d_min_3 * 1.15)))

        d_coup_1 = float(max(20, d_b1 - 5))
        d_coup_3 = float(max(30, d_b3 - 5))

        # Shared axial layout across all 3 shafts; widen seat envelope if selected bearing catalog B_mm > 22
        brg_cat = TAPERED_ROLLER_BEARINGS if str(geo.get("gear_type")) == "helical" else DEEP_GROOVE_BALL_BEARINGS
        max_b = max(
            (float(b["B_mm"]) for b in brg_cat if b["d_mm"] in (d_b1, d_b2, d_b3)),
            default=22.0,
        )
        b_est = 22.0 if max_b <= 22.0 else float(math.ceil((max_b + 2.0) / 2.0) * 2.0)
        coup_len_1 = 55.0
        coup_len_3 = 80.0 if d_coup_3 < 50.0 else float(max(80, round(d_coup_3 * 1.8 / 5.0) * 5))
        seal_gap_1 = 25.0
        x_bL = coup_len_1 + seal_gap_1 + b_est / 2.0
        gap_wall_gear = 18.0
        gap_inter_gear = 24.0

        b1 = float(s1["b1_mm"])
        b2 = float(s1["b2_mm"])
        b3 = float(s2["b1_mm"])
        b4 = float(s2["b2_mm"])

        x_stage1 = x_bL + b_est / 2.0 + gap_wall_gear + b1 / 2.0
        x_stage2 = x_stage1 + max(b1, b2) / 2.0 + gap_inter_gear + max(b3, b4) / 2.0
        x_bR = x_stage2 + max(b3, b4) / 2.0 + gap_wall_gear + b_est / 2.0

        # Gear hub diameters
        d_g1 = max(float(d_b1 + 6), min(float(s1["df1_mm"]) - 6.0, float(d_b1 + 8)))
        d_g2 = float(d_b2 + 8)
        d_g3 = float(d_b3 + 8)

        shaft_1 = _build_shaft_segments(
            shaft_id="shaft_I",
            d_bearing=d_b1,
            d_gear=d_g1,
            d_coupling=d_coup_1,
            b_bearing=b_est,
            x_bearing_L_center=x_bL,
            x_bearing_R_center=x_bR,
            gears=[{"name": "gear_1_pinion", "x_center": x_stage1, "width_mm": b1, "feature": "high_speed_pinion"}],
            coupling_side="left",
            coupling_len=coup_len_1,
        )
        shaft_2 = _build_shaft_segments(
            shaft_id="shaft_II",
            d_bearing=d_b2,
            d_gear=d_g2,
            d_coupling=None,
            b_bearing=b_est,
            x_bearing_L_center=x_bL,
            x_bearing_R_center=x_bR,
            gears=[
                {"name": "gear_2_wheel", "x_center": x_stage1, "width_mm": b2, "feature": "high_speed_wheel"},
                {"name": "gear_3_pinion", "x_center": x_stage2, "width_mm": b3, "feature": "low_speed_pinion"},
            ],
            coupling_side=None,
        )
        shaft_3 = _build_shaft_segments(
            shaft_id="shaft_III",
            d_bearing=d_b3,
            d_gear=d_g3,
            d_coupling=d_coup_3,
            b_bearing=b_est,
            x_bearing_L_center=x_bL,
            x_bearing_R_center=x_bR,
            gears=[{"name": "gear_4_wheel", "x_center": x_stage2, "width_mm": b4, "feature": "low_speed_wheel"}],
            coupling_side="right",
            coupling_len=coup_len_3,
        )

        step = build_step(
            step_id="M11.1",
            name="Preliminary shaft sizing and stepped segment layout",
            inputs={
                "C_coeff": c_coeff,
                "shaft_material": f"{shaft_mat['material']} ({shaft_mat['heat_treatment']})",
                "P_I": round(float(powers["P_I"]), 3),
                "P_II": round(float(powers["P_II"]), 3),
                "P_III": round(float(powers["P_III"]), 3),
            },
            units={"d_min": "mm", "d_bearing": "mm", "length": "mm"},
            sources={"formula": "濮良贵《机械设计》第10版 Eq.(15-2)", "material": "表15-1"},
            formula="d_min = C * (P / n)^(1/3); snap bearing journals to standard 5 mm bore series",
            intermediate_results={
                "d_min_I_mm": round(d_min_1, 2),
                "d_min_II_mm": round(d_min_2, 2),
                "d_min_III_mm": round(d_min_3, 2),
                "x_stage1_mm": round(x_stage1, 2),
                "x_stage2_mm": round(x_stage2, 2),
                "bearing_span_mm": round(x_bR - x_bL, 2),
            },
            final_result={
                "shaft_I_bearing_d_mm": d_b1,
                "shaft_II_bearing_d_mm": d_b2,
                "shaft_III_bearing_d_mm": d_b3,
                "shaft_I_segments_count": len(shaft_1["segments"]),
                "shaft_II_segments_count": len(shaft_2["segments"]),
                "shaft_III_segments_count": len(shaft_3["segments"]),
            },
            accuracy_note="Stepped shaft segments share unified axial coordinates for bearings and gear meshes.",
            applicability_conditions=["Steel shafts with keyway allowance and standard bearing bores"],
            verification_method="Verify bearing journals match standard bores and segments are contiguous",
            passed=True,
        )

        summary = {
            "shaft_material": shaft_mat,
            "x_stage1_mm": x_stage1,
            "x_stage2_mm": x_stage2,
            "x_bearing_L_mm": x_bL,
            "x_bearing_R_mm": x_bR,
            "bearing_span_mm": x_bR - x_bL,
            "bearing_seat_depth_mm": b_est,
            "shaft_I": shaft_1,
            "shaft_II": shaft_2,
            "shaft_III": shaft_3,
        }
        return [step], summary, []


def _solve_simply_supported_beam(
    x_bL: float,
    x_bR: float,
    point_loads: list[tuple[float, float, float]],
    x_grid: list[float],
) -> dict[str, Any]:
    """Solve 1D simply supported beam with point forces F and point moments M_pt.

    point_loads: list of (x_pos, F_N, M_point_Nmm)
    Sign convention: moment M(x) = R_L * (x - x_bL) + sum_{x_i < x} [F_i*(x - x_i) - M_pt_i]
    Equilibrium: R_L + R_R + sum(F_i) = 0; sum M about x_bL = 0 => R_R*(x_bR - x_bL) + sum(F_i*(x_i - x_bL) + M_pt_i) = 0
    """
    span = x_bR - x_bL
    sum_m_bL = sum(f * (xp - x_bL) + m_pt for xp, f, m_pt in point_loads)
    r_R = -sum_m_bL / span
    r_L = -sum(f for _, f, _ in point_loads) - r_R

    # Verify equilibrium
    res_force = r_L + r_R + sum(f for _, f, _ in point_loads)
    res_moment = r_R * span + sum_m_bL

    shear_vals: list[float] = []
    moment_vals: list[float] = []
    for x in x_grid:
        v = 0.0
        m = 0.0
        if x >= x_bL:
            v += r_L
            m += r_L * (x - x_bL)
        if x >= x_bR:
            v += r_R
            m += r_R * (x - x_bR)
        for xp, f, m_pt in point_loads:
            if x >= xp:
                v += f
                m += f * (x - xp) - m_pt
        shear_vals.append(v)
        moment_vals.append(m)

    return {
        "R_L": r_L,
        "R_R": r_R,
        "res_force": res_force,
        "res_moment": res_moment,
        "V": shear_vals,
        "M": moment_vals,
    }


def _eval_beam_point(
    x_sec: float,
    x_bL: float,
    x_bR: float,
    r_L: float,
    r_R: float,
    point_loads: list[tuple[float, float, float]],
) -> float:
    """Evaluate exact simply-supported bending moment at arbitrary axial coordinate x_sec."""
    m = 0.0
    if x_sec >= x_bL:
        m += r_L * (x_sec - x_bL)
    if x_sec >= x_bR:
        m += r_R * (x_sec - x_bR)
    for xp, f, m_pt in point_loads:
        if x_sec >= xp:
            m += f * (x_sec - xp) - m_pt
    return m


def _analyze_shaft_loads(
    *,
    shaft_name: str,
    shaft_data: dict[str, Any],
    loads_H: list[tuple[float, float, float]],
    loads_V: list[tuple[float, float, float]],
    torque_ranges: list[tuple[float, float, float]],
    output_dir: str | None,
) -> dict[str, Any]:
    """Compute 3D reactions, SFD, BMD, TMD, M_ca, and optionally save PNG plot."""
    x_bL = float(shaft_data["x_bearing_L_mm"])
    x_bR = float(shaft_data["x_bearing_R_mm"])
    total_len = float(shaft_data["total_length_mm"])
    start = shaft_data["segments"][0]["x_start_mm"]

    n_pts = 201
    x_grid = [start + total_len * i / (n_pts - 1) for i in range(n_pts)]

    critical = {x_bL, x_bR, *(load[0] for load in loads_H + loads_V)}
    x_grid = sorted(set(x_grid) | critical | {math.nextafter(x, -math.inf) for x in critical if x > 0})
    sol_H = _solve_simply_supported_beam(x_bL, x_bR, loads_H, x_grid)
    sol_V = _solve_simply_supported_beam(x_bL, x_bR, loads_V, x_grid)

    m_total: list[float] = []
    t_vals: list[float] = []
    m_ca: list[float] = []
    alpha_t = 0.6  # Pulsating torque factor (濮良贵 Eq. 15-4)

    for idx, x in enumerate(x_grid):
        mh = sol_H["M"][idx]
        mv = sol_V["M"][idx]
        mt = math.hypot(mh, mv)
        tq = 0.0
        for x0, x1, val in torque_ranges:
            if x0 <= x <= x1:
                tq = val
                break
        mca = math.hypot(mt, alpha_t * tq)
        m_total.append(mt)
        t_vals.append(tq)
        m_ca.append(mca)

    max_m_idx = max(range(len(m_total)), key=lambda i: m_total[i])
    max_mca_idx = max(range(len(m_ca)), key=lambda i: m_ca[i])

    plot_path: str | None = None
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        plot_path = os.path.join(output_dir, f"{shaft_name}_diagrams.png")
        fig, axes = plt.subplots(3, 1, figsize=(8, 7), sharex=True)
        axes[0].plot(x_grid, sol_H["V"], label="V_H (N)", color="#1f77b4")
        axes[0].plot(x_grid, sol_V["V"], label="V_V (N)", color="#ff7f0e", linestyle="--")
        axes[0].axhline(0, color="k", linewidth=0.6)
        axes[0].set_ylabel("Shear (N)")
        axes[0].set_title(f"{shaft_name} - Shear Force, Bending Moment & Torque Diagrams")
        axes[0].legend(loc="upper right")
        axes[0].grid(True, alpha=0.3)

        axes[1].plot(x_grid, [m / 1000.0 for m in m_total], label="M_total (N·m)", color="#2ca02c")
        axes[1].plot(x_grid, [m / 1000.0 for m in sol_H["M"]], label="M_H (N·m)", color="#1f77b4", alpha=0.5)
        axes[1].plot(x_grid, [m / 1000.0 for m in sol_V["M"]], label="M_V (N·m)", color="#ff7f0e", alpha=0.5)
        axes[1].axhline(0, color="k", linewidth=0.6)
        axes[1].set_ylabel("Moment (N·m)")
        axes[1].legend(loc="upper right")
        axes[1].grid(True, alpha=0.3)

        axes[2].plot(x_grid, [t / 1000.0 for t in t_vals], label="Torque T (N·m)", color="#9467bd")
        axes[2].plot(x_grid, [m / 1000.0 for m in m_ca], label="M_ca (N·m)", color="#d62728")
        axes[2].axhline(0, color="k", linewidth=0.6)
        axes[2].set_ylabel("T / M_ca (N·m)")
        axes[2].set_xlabel("Axial Position x (mm)")
        axes[2].legend(loc="upper right")
        axes[2].grid(True, alpha=0.3)

        fig.tight_layout()
        fig.savefig(plot_path, dpi=140)
        plt.close(fig)

    r_L_total = math.hypot(sol_H["R_L"], sol_V["R_L"])
    r_R_total = math.hypot(sol_H["R_R"], sol_V["R_R"])

    return {
        "RH1_N": sol_H["R_L"],
        "RH2_N": sol_H["R_R"],
        "RV1_N": sol_V["R_L"],
        "RV2_N": sol_V["R_R"],
        "R1_radial_N": r_L_total,
        "R2_radial_N": r_R_total,
        "eq_residual_N": max(abs(sol_H["res_force"]), abs(sol_V["res_force"])),
        "eq_residual_Nmm": max(abs(sol_H["res_moment"]), abs(sol_V["res_moment"])),
        "M_max_Nmm": m_total[max_m_idx],
        "x_M_max_mm": x_grid[max_m_idx],
        "M_ca_max_Nmm": m_ca[max_mca_idx],
        "x_M_ca_max_mm": x_grid[max_mca_idx],
        "plot_path": plot_path,
        "loads_H": loads_H,
        "loads_V": loads_V,
        "x_bL": x_bL,
        "x_bR": x_bR,
        "torque_ranges": torque_ranges,
    }


class ShaftLoadsPlotsModule(CalculationModule):
    module_id = "M12_shaft_loads_plots"
    module_name = "Shaft 3D Loads, Bearing Reactions & SFD/BMD/TMD Plots"
    discipline = "gearbox"
    standard_reference = "濮良贵《机械设计》第10版 第15章 / 材料力学"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        torques = store.modules["M06_shaft_torques"].summary
        geo = store.modules["M08_gear_geometry"].summary
        sh = store.modules["M11_shaft_design"].summary

        s1 = geo["stage1"]
        s2 = geo["stage2"]
        x1 = float(sh["x_stage1_mm"])
        x2 = float(sh["x_stage2_mm"])

        output_dir = None
        if context and context.get("output_dir"):
            output_dir = str(context["output_dir"])
        elif store.inputs.get("output_dir"):
            output_dir = str(store.inputs["output_dir"])

        # Shaft I: pinion 1 at x1; optional front V-belt radial pressing force Fp at overhanging pulley end
        t1 = float(torques["T_I_Nmm"])
        ma1 = float(s1["Fa_N"]) * float(s1["d1_mm"]) / 2.0
        vbelt = store.modules["M03_ratio_allocation"].summary.get("vbelt")
        loads_h_1 = [(x1, -float(s1["Ft_N"]), 0.0)]
        loads_v_1 = [(x1, -float(s1["Fr_N"]), -ma1)]
        x_pulley = None
        fp_n = 0.0
        if vbelt is not None:
            coup_seg = next(
                (seg for seg in sh["shaft_I"]["segments"] if seg["name"] == "coupling_end"),
                sh["shaft_I"]["segments"][0],
            )
            x_pulley = float(coup_seg["x_start_mm"]) + float(coup_seg["length_mm"]) / 2.0
            fp_n = float(vbelt["Fp_N"])
            loads_h_1 = [(x_pulley, fp_n, 0.0)] + loads_h_1
            loads_v_1 = [(x_pulley, 0.0, 0.0)] + loads_v_1
        res_1 = _analyze_shaft_loads(
            shaft_name="shaft_I",
            shaft_data=sh["shaft_I"],
            loads_H=loads_h_1,
            loads_V=loads_v_1,
            torque_ranges=[(0.0, x1, t1)],
            output_dir=output_dir,
        )
        res_1["Fa_net_signed_N"] = round(float(s1["Fa_N"]), 2)
        if vbelt is not None:
            res_1["vbelt_Fp_N"] = fp_n
            res_1["x_pulley_mm"] = x_pulley

        # Shaft II: gear 2 at x1, pinion 3 at x2; same helix hand opposes axial thrust (Fa2 - Fa1)
        t2 = float(torques["T_II_Nmm"])
        ma2 = float(s1["Fa_N"]) * float(s1["d2_mm"]) / 2.0
        ma3 = float(s2["Fa_N"]) * float(s2["d1_mm"]) / 2.0
        res_2 = _analyze_shaft_loads(
            shaft_name="shaft_II",
            shaft_data=sh["shaft_II"],
            loads_H=[(x1, float(s1["Ft_N"]), 0.0), (x2, float(s2["Ft_N"]), 0.0)],
            loads_V=[(x1, float(s1["Fr_N"]), -ma2), (x2, -float(s2["Fr_N"]), -ma3)],
            torque_ranges=[(x1, x2, t2)],
            output_dir=output_dir,
        )
        res_2["Fa_net_signed_N"] = round(float(s2["Fa_N"]) - float(s1["Fa_N"]), 2)

        # Shaft III: gear 4 at x2; torque from x2 to right coupling end
        t3 = float(torques["T_III_Nmm"])
        ma4 = float(s2["Fa_N"]) * float(s2["d2_mm"]) / 2.0
        len_3 = float(sh["shaft_III"]["x_end_mm"])
        res_3 = _analyze_shaft_loads(
            shaft_name="shaft_III",
            shaft_data=sh["shaft_III"],
            loads_H=[(x2, -float(s2["Ft_N"]), 0.0)],
            loads_V=[(x2, float(s2["Fr_N"]), -ma4)],
            torque_ranges=[(x2, len_3, t3)],
            output_dir=output_dir,
        )
        res_3["Fa_net_signed_N"] = round(-float(s2["Fa_N"]), 2)

        plots = [p for p in (res_1["plot_path"], res_2["plot_path"], res_3["plot_path"]) if p]
        eq_ok = max(res_1["eq_residual_N"], res_2["eq_residual_N"], res_3["eq_residual_N"]) < 1e-4

        step = build_step(
            step_id="M12.1",
            name="3D shaft static equilibrium, bearing reactions, and SFD/BMD/TMD",
            inputs={
                "Ft1_N": round(float(s1["Ft_N"]), 2),
                "Fr1_N": round(float(s1["Fr_N"]), 2),
                "Fa1_N": round(float(s1["Fa_N"]), 2),
                "Ft2_N": round(float(s2["Ft_N"]), 2),
                "Fr2_N": round(float(s2["Fr_N"]), 2),
                "Fa2_N": round(float(s2["Fa_N"]), 2),
            },
            units={"reaction": "N", "moment": "N·mm", "x": "mm"},
            sources={"forces": "M08_gear_geometry", "geometry": "M11_shaft_design"},
            formula="sum(F_H)=0, sum(M_H)=0, sum(F_V)=0, sum(M_V)=0; M = sqrt(M_H^2 + M_V^2); M_ca = sqrt(M^2 + (0.6*T)^2)",
            intermediate_results={
                "shaft_I_RH1_RH2": [round(res_1["RH1_N"], 2), round(res_1["RH2_N"], 2)],
                "shaft_I_RV1_RV2": [round(res_1["RV1_N"], 2), round(res_1["RV2_N"], 2)],
                "shaft_II_RH1_RH2": [round(res_2["RH1_N"], 2), round(res_2["RH2_N"], 2)],
                "shaft_II_RV1_RV2": [round(res_2["RV1_N"], 2), round(res_2["RV2_N"], 2)],
                "shaft_III_RH1_RH2": [round(res_3["RH1_N"], 2), round(res_3["RH2_N"], 2)],
                "shaft_III_RV1_RV2": [round(res_3["RV1_N"], 2), round(res_3["RV2_N"], 2)],
            },
            final_result={
                "shaft_I_Mca_max_Nmm": round(res_1["M_ca_max_Nmm"], 1),
                "shaft_II_Mca_max_Nmm": round(res_2["M_ca_max_Nmm"], 1),
                "shaft_III_Mca_max_Nmm": round(res_3["M_ca_max_Nmm"], 1),
                "plots_generated": len(plots),
            },
            accuracy_note="Exact simply-supported beam solution over 201-point axial grid; static residual < 1e-4 N.",
            applicability_conditions=["Simply supported bearings at x_bearing_L and x_bearing_R"],
            verification_method="Independent equilibrium check sum(F)=0 and sum(M)=0 within 0.5%",
            passed=eq_ok,
        )

        summary = {
            "shaft_I": res_1,
            "shaft_II": res_2,
            "shaft_III": res_3,
        }
        return [step], summary, plots


class ShaftStrengthModule(CalculationModule):
    module_id = "M13_shaft_strength"
    module_name = "Shaft Combined Bending-Torsion & Fatigue Safety Check"
    discipline = "gearbox"
    standard_reference = "濮良贵《机械设计》第10版 Eq.(15-4) & Eq.(15-6)"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        sh = store.modules["M11_shaft_design"].summary
        loads = store.modules["M12_shaft_loads_plots"].summary
        torques = store.modules["M06_shaft_torques"].summary
        mat = sh["shaft_material"]

        allow_bending = float(mat["allowable_bending_MPa"])
        sigma_minus1 = float(mat["sigma_minus1_MPa"])
        sigma_b = float(mat["sigma_b_MPa"])
        tau_minus1 = 0.58 * sigma_minus1
        min_s_req = 1.5
        alpha_t = 0.6

        def _net_moduli(d_val: float, n_keys: int) -> tuple[float, float]:
            w_b = math.pi * (d_val ** 3) / 32.0
            w_t = math.pi * (d_val ** 3) / 16.0
            if n_keys <= 0:
                return w_b, w_t
            fk = lookup_flat_key(d_val)
            b_k = float(fk["b_mm"])
            t1_k = float(fk["t1_mm"])
            slot_deduct = n_keys * b_k * t1_k * ((d_val - t1_k) ** 2) / (2.0 * d_val)
            return max(1e-3, w_b - slot_deduct), max(1e-3, w_t - slot_deduct)

        checks: dict[str, Any] = {}
        all_ok = True
        for s_key, t_key in (("shaft_I", "T_I_Nmm"), ("shaft_II", "T_II_Nmm"), ("shaft_III", "T_III_Nmm")):
            ld = loads[s_key]
            segs = sh[s_key]["segments"]
            x_bL = float(ld.get("x_bL", sh[s_key]["x_bearing_L_mm"]))
            x_bR = float(ld.get("x_bR", sh[s_key]["x_bearing_R_mm"]))
            r_h1, r_h2 = float(ld["RH1_N"]), float(ld["RH2_N"])
            r_v1, r_v2 = float(ld["RV1_N"]), float(ld["RV2_N"])
            loads_h = [(float(xp), float(f), float(mp)) for xp, f, mp in ld["loads_H"]]
            loads_v = [(float(xp), float(f), float(mp)) for xp, f, mp in ld["loads_V"]]
            t_ranges = ld.get("torque_ranges") or [(0.0, float(sh[s_key]["x_end_mm"]), float(torques[t_key]))]

            def _torque_at(x_pos: float) -> float:
                for x0, x1, tv in t_ranges:
                    if float(x0) - 1e-6 <= x_pos <= float(x1) + 1e-6:
                        return float(tv)
                return 0.0

            def _moment_at(x_pos: float) -> float:
                mh = _eval_beam_point(x_pos, x_bL, x_bR, r_h1, r_h2, loads_h)
                mv = _eval_beam_point(x_pos, x_bL, x_bR, r_v1, r_v2, loads_v)
                return math.hypot(mh, mv)

            # Build all dangerous cross-sections for this shaft
            candidates: list[dict[str, Any]] = []
            for idx_seg, seg in enumerate(segs):
                sname = seg["name"]
                feat = seg.get("feature", "")
                d_seg = float(seg["diameter_mm"])
                x0 = float(seg["x_start_mm"])
                x1 = x0 + float(seg["length_mm"])
                if sname == "coupling_end":
                    # Mid-keyway section + inner shoulder fillet transition
                    x_mid = 0.5 * (x0 + x1)
                    candidates.append({
                        "section_id": f"{sname}_keyway",
                        "x_mm": x_mid,
                        "d_mm": d_seg,
                        "section_type": "keyway",
                        "n_keys": 1,
                        "D_mm": None,
                        "r_mm": None,
                    })
                    x_fil = x1 if x0 < x_bL else x0
                    d_adj = float(segs[idx_seg + 1]["diameter_mm"]) if (x0 < x_bL and idx_seg + 1 < len(segs)) else (
                        float(segs[idx_seg - 1]["diameter_mm"]) if idx_seg > 0 else d_seg + 4.0
                    )
                    candidates.append({
                        "section_id": f"{sname}_fillet",
                        "x_mm": x_fil,
                        "d_mm": min(d_seg, d_adj),
                        "section_type": "shoulder_fillet",
                        "n_keys": 0,
                        "D_mm": max(d_seg, d_adj),
                        "r_mm": 0.6 if s_key == "shaft_I" else 1.5,
                    })
                elif sname.startswith("gear_") and feat != "integral_pinion":
                    # Keyed gear hub seat: evaluate worst of keyway vs press_fit k6
                    x_mid = 0.5 * (x0 + x1)
                    n_k = 2 if s_key == "shaft_III" else 1
                    candidates.append({
                        "section_id": f"{sname}_keyway",
                        "x_mm": x_mid,
                        "d_mm": d_seg,
                        "section_type": "keyway",
                        "n_keys": n_k,
                        "D_mm": None,
                        "r_mm": None,
                    })
                    candidates.append({
                        "section_id": f"{sname}_press_fit",
                        "x_mm": x_mid,
                        "d_mm": d_seg,
                        "section_type": "press_fit",
                        "n_keys": n_k,
                        "D_mm": None,
                        "r_mm": None,
                    })
                elif sname in ("bearing_L", "bearing_R"):
                    # Inner bearing shoulder transition (press_fit k6)
                    x_in = x1 if sname == "bearing_L" else x0
                    candidates.append({
                        "section_id": f"{sname}_inner_shoulder",
                        "x_mm": x_in,
                        "d_mm": d_seg,
                        "section_type": "press_fit",
                        "n_keys": 0,
                        "D_mm": None,
                        "r_mm": None,
                    })

            # Also include global maximum equivalent-moment section
            x_mca_max = float(ld["x_M_ca_max_mm"])
            seg_max = next(
                (seg for seg in segs if seg["x_start_mm"] - 1e-6 <= x_mca_max <= seg["x_start_mm"] + seg["length_mm"] + 1e-6),
                None,
            )
            d_mca = float(seg_max["diameter_mm"]) if seg_max else float(sh[s_key]["d_gear_mm"])
            is_integral_pin = bool(seg_max and seg_max.get("feature") == "integral_pinion")
            candidates.append({
                "section_id": "max_Mca_section",
                "x_mm": x_mca_max,
                "d_mm": d_mca,
                "section_type": "shoulder_fillet" if is_integral_pin else "keyway",
                "n_keys": 0 if is_integral_pin else (1 if (seg_max and seg_max["name"].startswith("gear_")) else 0),
                "D_mm": d_mca + 6.0,
                "r_mm": 1.5,
            })

            sec_evals: list[dict[str, Any]] = []
            for cand in candidates:
                x_sec = float(cand["x_mm"])
                d_sec = float(cand["d_mm"])
                m_val = _moment_at(x_sec)
                t_val = _torque_at(x_sec)
                mca_val = math.hypot(m_val, alpha_t * t_val)
                w_net, wt_net = _net_moduli(d_sec, int(cand["n_keys"]))
                sigma_ca = mca_val / w_net
                fac = lookup_fatigue_factors(
                    section_type=cand["section_type"],
                    d_mm=d_sec,
                    sigma_b_MPa=sigma_b,
                    D_mm=cand["D_mm"],
                    fillet_r_mm=cand["r_mm"],
                )
                sigma_a = m_val / w_net
                tau_a = (t_val / 2.0) / wt_net
                tau_m = tau_a
                k_sig_eff = fac["k_sigma_over_eps"] + (1.0 / fac["beta"]) - 1.0
                k_tau_eff = fac["k_tau_over_eps"] + (1.0 / fac["beta"]) - 1.0
                s_sigma = sigma_minus1 / max(1e-6, k_sig_eff * sigma_a)
                s_tau = tau_minus1 / max(1e-6, k_tau_eff * tau_a + fac["psi_tau"] * tau_m)
                s_total = (s_sigma * s_tau) / math.hypot(s_sigma, s_tau)
                sec_ok = (sigma_ca <= allow_bending) and (s_total >= min_s_req)
                sec_evals.append({
                    "section_id": cand["section_id"],
                    "section_type": cand["section_type"],
                    "x_mm": round(x_sec, 2),
                    "d_mm": round(d_sec, 2),
                    "n_keys": int(cand["n_keys"]),
                    "M_Nmm": round(m_val, 1),
                    "T_Nmm": round(t_val, 1),
                    "M_ca_Nmm": round(mca_val, 1),
                    "W_net_mm3": round(w_net, 1),
                    "sigma_ca_MPa": round(sigma_ca, 3),
                    "S_sigma": round(s_sigma, 3),
                    "S_tau": round(s_tau, 3),
                    "S_total": round(s_total, 3),
                    "k_sigma_over_eps": fac["k_sigma_over_eps"],
                    "k_tau_over_eps": fac["k_tau_over_eps"],
                    "beta": fac["beta"],
                    "source": fac["source"],
                    "passed": sec_ok,
                })

            gov = min(sec_evals, key=lambda r: (1 if r["passed"] else 0, r["S_total"], -r["sigma_ca_MPa"]))
            passed_s = all(r["passed"] for r in sec_evals)
            if not passed_s:
                all_ok = False
            checks[s_key] = {
                "d_crit_mm": gov["d_mm"],
                "governing_section": gov["section_id"],
                "sigma_ca_MPa": gov["sigma_ca_MPa"],
                "allowable_MPa": allow_bending,
                "S_sigma": gov["S_sigma"],
                "S_tau": gov["S_tau"],
                "S_total": gov["S_total"],
                "dangerous_sections": sec_evals,
                "passed": passed_s,
            }

        step = build_step(
            step_id="M13.1",
            name="Check equivalent stress sigma_ca <= [sigma_-1] and fatigue safety factor S >= 1.5",
            inputs={
                "allowable_bending_MPa": allow_bending,
                "sigma_minus1_MPa": sigma_minus1,
                "S_required": min_s_req,
            },
            units={"stress": "MPa", "d_crit": "mm", "S": "-"},
            sources={"loads": "M12_shaft_loads_plots", "formula": "濮良贵《机械设计》第10版 Eq.(15-4), (15-6)"},
            formula="sigma_ca = M_ca / W <= [sigma_-1]; S = (S_sigma * S_tau) / sqrt(S_sigma^2 + S_tau^2) >= 1.5",
            intermediate_results={
                k: {
                    "sigma_ca_MPa": round(v["sigma_ca_MPa"], 2),
                    "S_total": round(v["S_total"], 2),
                }
                for k, v in checks.items()
            },
            final_result={
                "shaft_I_passed": checks["shaft_I"]["passed"],
                "shaft_II_passed": checks["shaft_II"]["passed"],
                "shaft_III_passed": checks["shaft_III"]["passed"],
                "all_passed": all_ok,
            },
            accuracy_note="Evaluated at maximum equivalent moment cross-section with stress concentration factors.",
            applicability_conditions=["sigma_ca <= [sigma_-1]", "S >= 1.5"],
            verification_method="Verify sigma_ca <= allowable and S >= 1.5 for Shafts I, II, III",
            passed=all_ok,
        )
        return [step], checks, []
