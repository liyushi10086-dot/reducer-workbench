"""Independent cross-verifier for gearbox calculation results (0.5% tolerance)."""
from __future__ import annotations

import math
from typing import Any

from plugins.gearbox.motor_drive import ETA_BEARING, ETA_COUPLING, ETA_GEAR
from shared.schemas import EngineeringDataStore


def verify_gearbox_store(
    store: EngineeringDataStore,
    rel_tol: float = 0.005,
) -> dict[str, Any]:
    """Independently recompute and verify torque, center distance, power chain, and equilibrium."""
    checks: list[dict[str, Any]] = []

    m1 = store.modules["M01_motor_selection"].summary
    m4 = store.modules["M04_shaft_powers"].summary
    m5 = store.modules["M05_shaft_speeds"].summary
    m6 = store.modules["M06_shaft_torques"].summary
    m8 = store.modules["M08_gear_geometry"].summary
    m11 = store.modules["M11_shaft_design"].summary
    m12 = store.modules["M12_shaft_loads_plots"].summary

    # 1. Power chain verification
    p_d = float(m1["P_d_kW"])
    eta_in = float(m1.get("eta_in", ETA_COUPLING))
    p1_exp = p_d * eta_in * ETA_BEARING
    p2_exp = p1_exp * ETA_GEAR * ETA_BEARING
    p3_exp = p2_exp * ETA_GEAR * ETA_BEARING
    for label, actual, exp in (
        ("P_I", float(m4["P_I"]), p1_exp),
        ("P_II", float(m4["P_II"]), p2_exp),
        ("P_III", float(m4["P_III"]), p3_exp),
    ):
        err = abs(actual - exp) / max(1e-9, abs(exp))
        checks.append({
            "check": f"power_chain_{label}",
            "actual": round(actual, 6),
            "expected": round(exp, 6),
            "rel_error": round(err, 8),
            "passed": err <= rel_tol,
        })

    # 2. Torque formula T = 9550 * P / n
    for idx, (p_k, n_k, t_k) in enumerate(
        (("P_I", "n_I", "T_I_Nm"), ("P_II", "n_II", "T_II_Nm"), ("P_III", "n_III", "T_III_Nm")),
        start=1,
    ):
        t_exp = 9550.0 * float(m4[p_k]) / float(m5[n_k])
        t_act = float(m6[t_k])
        err = abs(t_act - t_exp) / max(1e-9, abs(t_exp))
        checks.append({
            "check": f"torque_{t_k}",
            "actual": round(t_act, 6),
            "expected": round(t_exp, 6),
            "rel_error": round(err, 8),
            "passed": err <= rel_tol,
        })

    # 3. Center distance a = mn * (z1 + z2) / (2 * cos(beta))
    for st_key in ("stage1", "stage2"):
        st = m8[st_key]
        a_exp = float(st["mn_mm"]) * (int(st["z1"]) + int(st["z2"])) / (2.0 * math.cos(math.radians(float(st["beta_deg"]))))
        a_act = float(st["a_mm"])
        err = abs(a_act - a_exp) / max(1e-9, abs(a_exp))
        checks.append({
            "check": f"center_distance_{st_key}",
            "actual": round(a_act, 6),
            "expected": round(a_exp, 6),
            "rel_error": round(err, 8),
            "passed": err <= rel_tol,
        })

    # 4. Static force & moment equilibrium on all 3 shafts
    x_bL = float(m11["x_bearing_L_mm"])
    x_bR = float(m11["x_bearing_R_mm"])
    for s_key in ("shaft_I", "shaft_II", "shaft_III"):
        s_res = m12[s_key]
        for plane, r1_k, r2_k, loads_k in (
            ("H", "RH1_N", "RH2_N", "loads_H"),
            ("V", "RV1_N", "RV2_N", "loads_V"),
        ):
            r1 = float(s_res[r1_k])
            r2 = float(s_res[r2_k])
            loads = s_res[loads_k]
            sum_f = r1 + r2 + sum(float(f) for _, f, _ in loads)
            sum_m = r2 * (x_bR - x_bL) + sum(float(f) * (float(xp) - x_bL) + float(mp) for xp, f, mp in loads)
            f_scale = max(1.0, abs(r1) + abs(r2))
            m_scale = max(1.0, f_scale * (x_bR - x_bL))
            f_err = abs(sum_f) / f_scale
            m_err = abs(sum_m) / m_scale
            checks.append({
                "check": f"equilibrium_{s_key}_{plane}_force",
                "actual": round(sum_f, 6),
                "expected": 0.0,
                "rel_error": round(f_err, 8),
                "passed": f_err <= rel_tol,
            })
            checks.append({
                "check": f"equilibrium_{s_key}_{plane}_moment",
                "actual": round(sum_m, 6),
                "expected": 0.0,
                "rel_error": round(m_err, 8),
                "passed": m_err <= rel_tol,
            })

    all_passed = all(c["passed"] for c in checks)
    return {
        "verifier": "independent_gearbox_cross_verifier",
        "tolerance": rel_tol,
        "total_checks": len(checks),
        "passed_checks": sum(1 for c in checks if c["passed"]),
        "passed": all_passed,
        "checks": checks,
    }
