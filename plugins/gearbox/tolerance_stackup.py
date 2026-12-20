"""Stage 12A.7: Manufacturing tolerance stackup, GB/T 1800.2 fits, assembly access & housing detail checks."""
from __future__ import annotations

import math
from typing import Any

from shared.schemas import EngineeringDataStore

# GB/T 1800.2-2020 fundamental deviations & IT grades (in micrometers, um)
# Band keys: (d_min_excl, d_max_incl) -> (H7_ES, k6_ei, k6_es, IT6, IT7, IT8, js7_half)
_GB1800_BANDS: list[tuple[float, float, int, int, int, int, int, int, int]] = [
    (10.0, 18.0, 18, 1, 12, 11, 18, 27, 9),
    (18.0, 30.0, 21, 2, 15, 13, 21, 33, 10),
    (30.0, 50.0, 25, 2, 18, 16, 25, 39, 12),
    (50.0, 80.0, 30, 2, 21, 19, 30, 46, 15),
    (80.0, 120.0, 35, 3, 25, 22, 35, 54, 17),
    (120.0, 180.0, 40, 3, 28, 25, 40, 63, 20),
    (180.0, 250.0, 46, 4, 33, 29, 46, 72, 23),
]

# GB/T 1096 keyway width tolerances (b_mm -> (N9_EI, N9_ES, JS9_half, h9_ei)) in um
_KEY_WIDTH_TOL: dict[int, tuple[int, int, int, int]] = {
    5: (-30, 0, 15, -30),
    6: (-30, 0, 15, -30),
    8: (-36, 0, 18, -36),
    10: (-36, 0, 18, -36),
    12: (-43, 0, 21, -43),
    14: (-43, 0, 21, -43),
    16: (-43, 0, 21, -43),
    18: (-43, 0, 21, -43),
    20: (-52, 0, 26, -52),
    22: (-52, 0, 26, -52),
    25: (-52, 0, 26, -52),
}


def _band(d_mm: float) -> tuple[float, float, int, int, int, int, int, int, int]:
    for row in _GB1800_BANDS:
        if row[0] < d_mm <= row[1]:
            return row
    if d_mm <= _GB1800_BANDS[0][0]:
        return _GB1800_BANDS[0]
    return _GB1800_BANDS[-1]


def evaluate_tolerance_and_reliability(
    store: EngineeringDataStore,
    cad_spec: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate GB/T 1800.2 fits, worst-case backlash, axial tolerance stackup, assembly access, and housing details."""
    mods = store.modules
    m08 = mods["M08_gear_geometry"].summary
    m11 = mods["M11_shaft_design"].summary
    m14 = mods["M14_bearing_selection"].summary
    m15 = mods["M15_bearing_life"].summary
    m16 = mods["M16_flat_keys"].summary
    m18 = mods["M18_housing_design"].summary
    m19 = mods["M19_lubrication_sealing"].summary

    failed_checks: list[str] = []

    # 1. GB/T 1800.2-2020 Cylindrical & Key Fits
    fits: list[dict[str, Any]] = []
    for sk in ("shaft_I", "shaft_II", "shaft_III"):
        brg = m14["selected"][sk]
        d_b = float(brg["d_mm"])
        D_b = float(brg["D_mm"])
        _, _, h7_es_d, k6_ei_d, k6_es_d, _, _, _, _ = _band(d_b)
        _, _, h7_es_D, _, _, _, it7_D, _, _ = _band(D_b)

        # Bearing P0 inner ring bore tolerance: 0 / -10..-15 um; shaft k6: [+k6_ei, +k6_es]
        inner_ei = -10 if d_b <= 30 else (-12 if d_b <= 50 else -15)
        inner_es = 0
        min_clr_in = inner_ei - k6_es_d
        max_clr_in = inner_es - k6_ei_d
        fits.append({
            "location": f"{sk}_bearing_inner",
            "fit": f"φ{int(d_b)} P0/k6",
            "min_clearance_um": min_clr_in,
            "max_clearance_um": max_clr_in,
            "fit_type": "interference_or_transition",
            "passed": (min_clr_in < 0 and max_clr_in <= 0),
        })

        # Bearing P0 outer ring OD tolerance: 0 / -11..-18 um; housing bore H7: [0, +h7_es_D]
        outer_ei = -11 if D_b <= 80 else (-15 if D_b <= 150 else -18)
        outer_es = 0
        min_clr_out = 0 - outer_es
        max_clr_out = h7_es_D - outer_ei
        fits.append({
            "location": f"{sk}_bearing_outer",
            "fit": f"φ{int(D_b)} H7/P0",
            "min_clearance_um": min_clr_out,
            "max_clearance_um": max_clr_out,
            "fit_type": "clearance_for_axial_adjustment",
            "passed": (min_clr_out >= 0 and max_clr_out <= it7_D + 25),
        })

    for gkey in ("gear_2", "gear_3", "gear_4"):
        g = cad_spec["gears"][gkey]
        bore = float(g["bore_d"])
        _, _, h7_es, k6_ei, k6_es, _, _, _, _ = _band(bore)
        min_clr = 0 - k6_es
        max_clr = h7_es - k6_ei
        fits.append({
            "location": f"{gkey}_hub",
            "fit": f"φ{bore:g} H7/k6",
            "min_clearance_um": min_clr,
            "max_clearance_um": max_clr,
            "fit_type": "transition_interference",
            "passed": (min_clr < 0 and max_clr > 0),
        })

    for kname, kd in m16.get("keys", {}).items():
        b_w = int(round(float(kd["b_mm"])))
        n9_ei, n9_es, js9_h, h9_ei = _KEY_WIDTH_TOL.get(b_w, (-43, 0, 21, -43))
        fits.append({
            "location": f"{kname}_shaft_slot",
            "fit": f"{b_w} N9/h9",
            "min_clearance_um": n9_ei - 0,
            "max_clearance_um": n9_es - h9_ei,
            "fit_type": "key_tight_transition",
            "passed": (n9_ei < 0),
        })
        if kname.endswith("_hub"):
            fits.append({
                "location": f"{kname}_hub_slot",
                "fit": f"{b_w} JS9/h9",
                "min_clearance_um": -js9_h - 0,
                "max_clearance_um": js9_h - h9_ei,
                "fit_type": "key_transition",
                "passed": True,
            })

    fits_passed = all(f["passed"] for f in fits)
    if not fits_passed:
        failed_checks.append("cylindrical_or_key_fit_invalid")

    # 2. Center distance tolerance & worst-case backlash (no thermal jamming)
    alpha_rad = math.radians(20.0)
    backlash_checks: list[dict[str, Any]] = []
    for st_key, gkey in (("stage1", "gear_1"), ("stage2", "gear_3")):
        st = m08[st_key]
        a_mm = float(st["a_mm"])
        _, _, _, _, _, _, _, _, js7_half = _band(a_mm)
        fa_mm = max(0.025, js7_half / 1000.0)
        nom_backlash = float(cad_spec["gears"][gkey].get("backlash_mm", 0.1))
        # Steel-housing ΔT=35C differential thermal reduction conservatively <= 0.015 mm
        thermal_red = 0.015
        j_n_min = nom_backlash - 2.0 * fa_mm * math.sin(alpha_rad) - thermal_red
        ok_b = j_n_min >= 0.02
        if not ok_b:
            failed_checks.append(f"{st_key}_worst_case_backlash_jam")
        backlash_checks.append({
            "stage": st_key,
            "a_mm": round(a_mm, 3),
            "fa_tol_mm": round(fa_mm, 4),
            "nominal_backlash_mm": nom_backlash,
            "thermal_reduction_mm": thermal_red,
            "j_n_min_mm": round(j_n_min, 4),
            "passed": ok_b,
        })

    # 3. Axial tolerance stackup (worst-case & RSS) per shaft + wall clearance
    span_mm = float(m11.get("bearing_span_mm", 150.0))
    _, _, _, _, _, _, _, it8_span_um, _ = _band(min(250.0, span_mm))
    span_tol_half = max(0.05, it8_span_um / 2000.0)
    brg_b_tol_half = 0.06  # GB/T 307.1 0/-0.12 mm -> +/-0.06 around midpoint
    cap_reg_tol_half = 0.10
    sleeve_tol_half = 0.12  # GB/T 1804-m

    h = cad_spec["housing"]
    wall_t = float(h.get("wall_thickness", 10.0))
    z_cav_start = float(h["z_min"]) + float(h.get("seat_depth", 22.0))
    z_cav_end = float(h["z_max"]) - float(h.get("seat_depth", 22.0))

    axial_chains: list[dict[str, Any]] = []
    life_eval = m15.get("life_eval", {})
    for sk in ("shaft_I", "shaft_II", "shaft_III"):
        ax_set = life_eval.get(sk, {}).get("axial_setting", {})
        shim_mm = float(ax_set.get("shim_pack_mm", 0.5))
        therm_mm = float(ax_set.get("thermal_expansion_mm", 0.06))
        # Tolerances along bearing span: housing span + 2 bearings + 2 sleeves/shoulders + 2 cap registers
        tols = [span_tol_half, brg_b_tol_half, brg_b_tol_half, sleeve_tol_half, sleeve_tol_half, cap_reg_tol_half, cap_reg_tol_half]
        wc_half = sum(tols)
        rss_half = math.sqrt(sum(t * t for t in tols))

        # Check worst-case gear-to-housing inner wall axial clearance
        sh_gears = [g for g in cad_spec["gears"].values() if g["shaft"] == sk]
        min_wall_clr = min(
            min((g["x_center_mm"] - g["b"] / 2.0) - z_cav_start, z_cav_end - (g["x_center_mm"] + g["b"] / 2.0))
            for g in sh_gears
        )
        wc_wall_clr = min_wall_clr - wc_half
        ok_chain = (shim_mm >= rss_half + therm_mm) and (wc_wall_clr >= 8.0)
        if not ok_chain:
            failed_checks.append(f"{sk}_axial_tolerance_stackup")
        axial_chains.append({
            "shaft": sk,
            "bearing_span_mm": round(span_mm, 2),
            "worst_case_half_mm": round(wc_half, 4),
            "rss_half_mm": round(rss_half, 4),
            "thermal_expansion_mm": therm_mm,
            "shim_pack_mm": shim_mm,
            "min_gear_wall_clearance_mm": round(min_wall_clr, 2),
            "worst_case_wall_clearance_mm": round(wc_wall_clr, 2),
            "passed": ok_chain,
        })

    # 4. assembly_access check
    asm_rev = cad_spec.get("assembly_review", {})
    paths = asm_rev.get("paths", [])
    paths_ok = bool(paths) and all(float(p["diametral_margin"]) >= 0.0 for p in paths) and not asm_rev.get("failed")
    fb_od = float(cad_spec.get("hardware", {}).get("bolt_1", {}).get("od", 10.0))
    flange_w = float(h.get("flange_width", 32.0))
    wrench_ok = flange_w >= 2.2 * fb_od
    jack_holes = h.get("jacking_holes", [])
    jack_ok = len(jack_holes) == 2
    insp = h.get("inspection", {})
    insp_ok = float(insp.get("port_lx", 0.0)) >= 12.0 and float(insp.get("port_lz", 0.0)) >= 10.0
    access_ok = paths_ok and wrench_ok and jack_ok and insp_ok
    if not access_ok:
        failed_checks.append("assembly_access_failed")

    # 5. housing_details check
    delta = float(h.get("delta_mm", wall_t))
    delta1 = float(h.get("delta1_mm", wall_t))
    flange_t = float(h.get("flange_thickness", 14.0))
    foot_t = float(h.get("foot", 16.0))
    bath = h.get("oil_bath", {})
    bath_ok = bool(
        bath
        and bath.get("shaft_clear")
        and bath.get("hub_clear")
        and float(bath["min_litres"]) <= float(bath["recommended_oil_volume_L"]) <= float(bath["max_litres"])
        and float(bath["recommended_oil_volume_L"]) >= float(bath.get("thermal_min_oil_volume_L", 0.0))
    )
    accessories_ok = all(k in cad_spec.get("hardware", {}) for k in ("breather", "drain_plug", "oil_dipstick", "inspection_cover"))
    housing_ok = (
        delta >= 8.0
        and delta1 >= 0.85 * delta
        and flange_t >= 1.4 * delta
        and foot_t >= 2.0 * delta
        and bath_ok
        and accessories_ok
    )
    if not housing_ok:
        failed_checks.append("housing_details_failed")

    overall_passed = (len(failed_checks) == 0)
    return {
        "version": "1.0",
        "passed": overall_passed,
        "failed_checks": failed_checks,
        "fits": {"passed": fits_passed, "items": fits},
        "backlash_check": {"passed": all(b["passed"] for b in backlash_checks), "stages": backlash_checks},
        "tolerance_stackup": {"passed": all(a["passed"] for a in axial_chains), "shafts": axial_chains},
        "assembly_access": {
            "passed": access_ok,
            "paths_ok": paths_ok,
            "wrench_clearance_ok": wrench_ok,
            "jacking_screws_ok": jack_ok,
            "inspection_port_ok": insp_ok,
        },
        "housing_details": {
            "passed": housing_ok,
            "delta_mm": delta,
            "delta1_mm": delta1,
            "flange_thickness_mm": flange_t,
            "foot_mm": foot_t,
            "oil_bath_ok": bath_ok,
            "accessories_ok": accessories_ok,
        },
    }
