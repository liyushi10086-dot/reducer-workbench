"""Modules 14-15: Rolling bearing selection and L10h fatigue life verification."""
from __future__ import annotations

from typing import Any

from core.calculation_engine.framework import CalculationModule, build_step
from plugins.gearbox.catalogs import DEEP_GROOVE_BALL_BEARINGS, TAPERED_ROLLER_BEARINGS
from plugins.gearbox.standards import resolve_standard
from shared.schemas import CalculationStep, EngineeringDataStore


def _select_bearing_for_shaft(
    *,
    d_mm: int,
    gear_type: str,
    fr1_N: float,
    fr2_N: float,
    fa_ext_signed_N: float,
    n_rpm: float,
    service_life_h: float,
    fd: float,
    bearing_span_mm: float = 150.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Select bearing matching journal d_mm, compute axial forces, static S0 >= 1.0, and L10h >= service_life_h."""
    if gear_type == "helical":
        candidates = [b for b in TAPERED_ROLLER_BEARINGS if b["d_mm"] == d_mm]
        candidates.sort(key=lambda b: b["Cr_kN"])
        eps = 10.0 / 3.0
    else:
        candidates = [b for b in DEEP_GROOVE_BALL_BEARINGS if b["d_mm"] == d_mm]
        candidates.sort(key=lambda b: b["Cr_kN"])
        eps = 3.0

    if not candidates:
        raise ValueError(f"No catalog bearing found for bore d={d_mm} mm")

    best_eval: dict[str, Any] | None = None
    best_bearing: dict[str, Any] = candidates[-1]

    for brg in candidates:
        if brg["type"] == "tapered_roller":
            y_val = float(brg["Y"])
            y0_val = float(brg["Y0"])
            fs1 = fr1_N / (2.0 * y_val)
            fs2 = fr2_N / (2.0 * y_val)
            if fs1 + fa_ext_signed_N > fs2:
                fa2 = fs1 + fa_ext_signed_N
                fa1 = fs1
                pressed_end = "right"
            else:
                fa1 = fs2 - fa_ext_signed_N
                fa2 = fs2
                pressed_end = "left"
            arrangement = "face_to_face_X"
            target_clearance = [0.03, 0.08]
        else:
            fs1 = 0.0
            fs2 = 0.0
            if fa_ext_signed_N < 0.0:
                fa1 = abs(fa_ext_signed_N)
                fa2 = 0.0
                pressed_end = "left"
            else:
                fa1 = 0.0
                fa2 = abs(fa_ext_signed_N)
                pressed_end = "right" if fa_ext_signed_N > 0.0 else "balanced"
            arrangement = "two_end_fixed_thermal_clearance"
            target_clearance = [0.25, 0.40]

        def eq_load(fr: float, fa: float) -> float:
            if fr <= 1e-6:
                return fa
            if fa / fr <= float(brg["e"]):
                return fr
            return float(brg["X"]) * fr + float(brg["Y"]) * fa

        def static_eq_load(fr: float, fa: float) -> float:
            if brg["type"] == "tapered_roller":
                return max(fr, 0.5 * fr + float(brg["Y0"]) * fa)
            return max(fr, 0.6 * fr + 0.5 * fa)

        p1_N = fd * eq_load(fr1_N, fa1)
        p2_N = fd * eq_load(fr2_N, fa2)
        cr_N = float(brg["Cr_kN"]) * 1000.0
        c0r_N = float(brg["C0r_kN"]) * 1000.0
        l10h_1 = (1e6 / (60.0 * n_rpm)) * ((cr_N / max(1.0, p1_N)) ** eps)
        l10h_2 = (1e6 / (60.0 * n_rpm)) * ((cr_N / max(1.0, p2_N)) ** eps)
        min_l10h = min(l10h_1, l10h_2)

        p0_1 = static_eq_load(fr1_N, fa1)
        p0_2 = static_eq_load(fr2_N, fa2)
        s0_min = min(c0r_N / max(1.0, p0_1), c0r_N / max(1.0, p0_2))
        static_ok = s0_min >= 1.0
        thermal_exp_mm = round(1.15e-5 * float(bearing_span_mm) * 35.0, 4)

        eval_info = {
            "P1_N": p1_N,
            "P2_N": p2_N,
            "Fa1_N": fa1,
            "Fa2_N": fa2,
            "L10h_1_h": l10h_1,
            "L10h_2_h": l10h_2,
            "L10h_min_h": min_l10h,
            "S0_min": round(s0_min, 3),
            "static_passed": static_ok,
            "axial_setting": {
                "arrangement": arrangement,
                "pressed_end": pressed_end,
                "Fs1_N": round(fs1, 2),
                "Fs2_N": round(fs2, 2),
                "Fa_ext_signed_N": round(fa_ext_signed_N, 2),
                "Fa1_N": round(fa1, 2),
                "Fa2_N": round(fa2, 2),
                "S0_min": round(s0_min, 3),
                "static_passed": static_ok,
                "thermal_expansion_mm": thermal_exp_mm,
                "target_axial_clearance_mm": target_clearance,
                "shim_pack_mm": 0.5,
                "adjustment_method": "端盖与箱体端面间加减 0.05/0.1/0.2 mm 铜质调整垫片组，总厚 0.5 mm",
            },
            "passed": (min_l10h >= service_life_h) and static_ok,
        }
        best_bearing = brg
        best_eval = eval_info
        if eval_info["passed"]:
            break

    assert best_eval is not None
    return best_bearing, best_eval


class BearingSelectionModule(CalculationModule):
    module_id = "M14_bearing_selection"
    module_name = "Rolling Bearing Selection (Shafts I, II, III)"
    discipline = "gearbox"
    standard_reference = "GB/T 276-2013 / GB/T 297-2017"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        std = resolve_standard(store.standard_reference)
        sh = store.modules["M11_shaft_design"].summary
        loads = store.modules["M12_shaft_loads_plots"].summary
        speeds = store.modules["M05_shaft_speeds"].summary
        geo = store.modules["M08_gear_geometry"].summary

        gear_type = str(geo["gear_type"])
        service_life_h = float(store.inputs.get("service_life_h", 15000.0))

        fa1_mesh = float(geo["stage1"]["Fa_N"])
        fa2_mesh = float(geo["stage2"]["Fa_N"])
        fa_map = {
            "shaft_I": float(loads["shaft_I"].get("Fa_net_signed_N", fa1_mesh)),
            "shaft_II": float(loads["shaft_II"].get("Fa_net_signed_N", fa2_mesh - fa1_mesh)),
            "shaft_III": float(loads["shaft_III"].get("Fa_net_signed_N", -fa2_mesh)),
        }
        span_mm = float(sh.get("bearing_span_mm", 150.0))
        n_map = {
            "shaft_I": float(speeds["n_I"]),
            "shaft_II": float(speeds["n_II"]),
            "shaft_III": float(speeds["n_III"]),
        }

        selected: dict[str, Any] = {}
        life_eval: dict[str, Any] = {}

        for s_key in ("shaft_I", "shaft_II", "shaft_III"):
            d_mm = int(sh[s_key]["d_bearing_mm"])
            fr1 = float(loads[s_key]["R1_radial_N"])
            fr2 = float(loads[s_key]["R2_radial_N"])
            brg, ev = _select_bearing_for_shaft(
                d_mm=d_mm,
                gear_type=gear_type,
                fr1_N=fr1,
                fr2_N=fr2,
                fa_ext_signed_N=fa_map[s_key],
                n_rpm=n_map[s_key],
                service_life_h=service_life_h,
                fd=std.load_temp_factor_fd,
                bearing_span_mm=span_mm,
            )
            selected[s_key] = brg
            life_eval[s_key] = ev

        step = build_step(
            step_id="M14.1",
            name="Select bearings matching shaft journal diameters",
            inputs={
                "gear_type": gear_type,
                "d_I_mm": selected["shaft_I"]["d_mm"],
                "d_II_mm": selected["shaft_II"]["d_mm"],
                "d_III_mm": selected["shaft_III"]["d_mm"],
            },
            units={"d_mm": "mm", "D_mm": "mm", "B_mm": "mm", "Cr_kN": "kN"},
            sources={"catalog": "GB/T 276 (62xx/63xx) & GB/T 297 (302xx)"},
            formula="Match bearing bore d == shaft journal diameter; choose 302xx for helical thrust or 62xx/63xx for spur",
            intermediate_results={"bearing_type": selected["shaft_I"]["type"]},
            final_result={
                "shaft_I_bearing": selected["shaft_I"]["designation"],
                "shaft_II_bearing": selected["shaft_II"]["designation"],
                "shaft_III_bearing": selected["shaft_III"]["designation"],
            },
            accuracy_note="Two identical bearings per shaft (left & right supports).",
            applicability_conditions=["Standard cylindrical bearing seats"],
            verification_method="Verify bearing bore d matches M11 shaft journal diameters",
            passed=True,
        )

        return [step], {"selected": selected, "life_eval": life_eval, "service_life_h": service_life_h}, []


class BearingLifeModule(CalculationModule):
    module_id = "M15_bearing_life"
    module_name = "Bearing Equivalent Dynamic Load & L10h Life Check"
    discipline = "gearbox"
    standard_reference = "GB/T 6391-2010 / ISO 281"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        m14 = store.modules["M14_bearing_selection"].summary
        selected = m14["selected"]
        life_eval = m14["life_eval"]
        service_life_h = float(m14["service_life_h"])

        all_ok = all(life_eval[k]["passed"] for k in ("shaft_I", "shaft_II", "shaft_III"))

        step = build_step(
            step_id="M15.1",
            name="Verify bearing equivalent load P and L10h >= service_life_h",
            inputs={
                "service_life_h": service_life_h,
                "bearings": {k: selected[k]["designation"] for k in ("shaft_I", "shaft_II", "shaft_III")},
            },
            units={"P_N": "N", "L10h": "h"},
            sources={"bearings": "M14_bearing_selection", "formula": "ISO 281 / GB/T 6391"},
            formula="P = f_d * (X * F_r + Y * F_a); L10h = (10^6 / (60*n)) * (C_r / P)^eps >= L_h_req",
            intermediate_results={
                k: {
                    "P1_N": round(life_eval[k]["P1_N"], 1),
                    "P2_N": round(life_eval[k]["P2_N"], 1),
                    "L10h_min_h": round(life_eval[k]["L10h_min_h"], 1),
                }
                for k in ("shaft_I", "shaft_II", "shaft_III")
            },
            final_result={
                "shaft_I_L10h_h": round(life_eval["shaft_I"]["L10h_min_h"], 1),
                "shaft_II_L10h_h": round(life_eval["shaft_II"]["L10h_min_h"], 1),
                "shaft_III_L10h_h": round(life_eval["shaft_III"]["L10h_min_h"], 1),
                "all_passed": all_ok,
            },
            accuracy_note="90% reliability basic rating life L10h with load-temperature factor f_d = 1.2.",
            applicability_conditions=["L10h >= service_life_h for all 6 bearings"],
            verification_method="Check L10h_min >= service_life_h for Shafts I, II, III",
            passed=all_ok,
        )

        return [step], {"life_eval": life_eval, "service_life_h": service_life_h, "passed": all_ok}, []
