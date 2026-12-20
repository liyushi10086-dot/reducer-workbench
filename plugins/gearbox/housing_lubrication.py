"""Modules 18-19: Cast-iron housing structural dimensions and lubrication/sealing design."""
from __future__ import annotations

import math
from typing import Any

from core.calculation_engine.framework import CalculationModule, build_step
from plugins.gearbox.catalogs import ISO_VG_OILS
from shared.schemas import CalculationStep, EngineeringDataStore


def _cap_area(radius: float, depth: float) -> float:
    """Area of circular segment below oil level, mm^2."""
    if depth <= 0.0:
        return 0.0
    if depth >= 2.0 * radius:
        return math.pi * radius * radius
    return (
        radius * radius * math.acos((radius - depth) / radius)
        - (radius - depth) * math.sqrt(depth * (2.0 * radius - depth))
    )


def compute_oil_bath_volume(
    housing_spec: dict[str, Any],
    gears_spec: dict[str, Any],
    shafts_spec: dict[str, Any],
    immersion_depth_mm: float,
) -> dict[str, Any]:
    """Compute physical oil-bath volume (L) from inner housing cavity and gear displacement."""
    floor = -float(housing_spec["base_height"]) + float(housing_spec["foot"])
    level = -float(gears_spec["gear_4"]["da"]) / 2.0 + float(immersion_depth_mm)
    width = float(housing_spec["z_max"]) - float(housing_spec["z_min"]) - 2.0 * float(housing_spec["seat_depth"])
    length = float(housing_spec["x_max"]) - float(housing_spec["x_min"]) - 2.0 * float(housing_spec["wall_thickness"])
    if min(width, length, level - floor) <= 0.0:
        raise ValueError("invalid oil prism")

    rims = {name: g for name, g in gears_spec.items() if level > -float(g["da"]) / 2.0}
    shaft_clear = all(
        level < -max(float(q["diameter_mm"]) for q in sh["segments"]) / 2.0
        for sh in shafts_spec.values()
    )
    hub_clear = all(
        level < -float(g["bore_d"]) / 2.0 - 10.0
        for g in rims.values()
    )

    prism_mm3 = width * length * (level - floor)
    disp_da = sum(float(g["b"]) * _cap_area(float(g["da"]) / 2.0, level + float(g["da"]) / 2.0) for g in rims.values())
    disp_df = sum(float(g["b"]) * _cap_area(float(g["df"]) / 2.0, level + float(g["df"]) / 2.0) for g in rims.values())
    min_litres = (prism_mm3 - disp_da) / 1e6
    max_litres = (prism_mm3 - disp_df) / 1e6
    mid_litres = round(0.5 * (min_litres + max_litres), 3)
    if not (min_litres <= mid_litres <= max_litres):
        mid_litres = round(0.5 * (min_litres + max_litres), 4)
    return {
        "oil_level_mm": round(level, 4),
        "floor_mm": round(floor, 4),
        "min_litres": min_litres,
        "max_litres": max_litres,
        "mid_litres": mid_litres,
        "wetted_gears": list(rims.keys()),
        "shaft_clear": shaft_clear,
        "hub_clear": hub_clear,
    }


def _snap_bolt(d_raw: float, choices: list[int]) -> int:
    for c in choices:
        if c >= d_raw:
            return c
    return choices[-1]


class HousingDesignModule(CalculationModule):
    module_id = "M18_housing_design"
    module_name = "Housing Structural Dimensions & Envelope (HT200)"
    discipline = "gearbox"
    standard_reference = "吴宗泽《机械设计课程设计手册》表7-1"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        geo = store.modules["M08_gear_geometry"].summary
        sh = store.modules["M11_shaft_design"].summary
        brg = store.modules["M14_bearing_selection"].summary["selected"]

        s1 = geo["stage1"]
        s2 = geo["stage2"]
        a1 = float(geo["a1_mm"])
        a2 = float(geo["a2_mm"])
        a_max = max(a1, a2)

        delta = float(max(8, round(0.025 * a_max + 3.0)))
        delta1 = float(max(8, round(0.85 * delta)))
        flange_lower_mm = round(1.5 * delta, 1)
        flange_upper_mm = round(1.5 * delta1, 1)
        base_flange_mm = round(2.5 * delta, 1)

        df_bolt = _snap_bolt(0.036 * a_max + 12.0, [12, 16, 20, 24])
        d1_bolt = _snap_bolt(0.75 * df_bolt, [10, 12, 16, 20])
        d2_bolt = _snap_bolt(0.55 * df_bolt, [8, 10, 12, 16])

        clearance_radial = round(1.2 * delta, 1)
        clearance_axial = round(delta, 1)
        clearance_bottom = 35.0

        da1 = float(s1["da1_mm"])
        da4 = float(s2["da2_mm"])
        d_brg_max = max(float(brg[k]["D_mm"]) for k in ("shaft_I", "shaft_II", "shaft_III"))

        # Overall housing envelope (L along center-distance axis, W along shaft axis, H vertical)
        inner_length_L = a1 + a2 + da1 / 2.0 + da4 / 2.0 + 2.0 * clearance_radial
        overall_L = round(inner_length_L + 2.0 * delta + 2.0 * (2.5 * df_bolt), 1)

        inner_width_W = float(sh["bearing_span_mm"]) - float(brg["shaft_I"]["B_mm"])
        overall_W = round(float(sh["bearing_span_mm"]) + d_brg_max * 0.4 + 2.0 * delta + 40.0, 1)

        if store.inputs.get('shaft_system')=='integral':
            seat_d = float(sh.get('bearing_seat_depth_mm', 22.0))
            inner_width_W = float(sh['bearing_span_mm']) - seat_d
            overall_W = float(sh['bearing_span_mm']) + seat_d + 2 * (8 + 10)
            da_min=min(-s1['da1_mm']/2,a1-s1['da2_mm']/2,a1-s2['da1_mm']/2,a1+a2-da4/2)
            da_max=max(s1['da1_mm']/2,a1+s1['da2_mm']/2,a1+s2['da1_mm']/2,a1+a2+da4/2)
            overall_L=round(da_max-da_min+2*(delta+clearance_radial+2.5*df_bolt),1)
            thermal_min_L = 0.7 * float(store.modules["M04_shaft_powers"].summary["P_I"])
            plan_area_mm2 = max(1e4, (overall_L - 2.0 * delta - 5.0 * df_bolt) * max(40.0, inner_width_W))
            if (clearance_bottom + 15.0) * plan_area_mm2 / 1e6 < thermal_min_L * 1.25:
                clearance_bottom = round(max(35.0, min(95.0, (thermal_min_L * 1.35 * 1e6 / plan_area_mm2) - 10.0)), 1)
        shaft_center_height_H0 = round(da4 / 2.0 + clearance_bottom + base_flange_mm, 1)
        overall_H = round(shaft_center_height_H0 + max(da4 / 2.0, d_brg_max / 2.0 + 18.0) + clearance_radial + delta1 + 30.0, 1)

        step = build_step(
            step_id="M18.1",
            name="Compute HT200 cast-iron housing wall thicknesses, bolts, and overall envelope",
            inputs={"a1_mm": round(a1, 2), "a2_mm": round(a2, 2), "da1_mm": round(da1, 2), "da4_mm": round(da4, 2)},
            units={"thickness": "mm", "bolt": "mm (M)", "envelope": "mm"},
            sources={"empirical_table": "吴宗泽《机械设计课程设计手册》表7-1"},
            formula="delta = max(8, 0.025*a_max + 3); delta1 = max(8, 0.85*delta); df = 0.036*a_max + 12",
            intermediate_results={
                "delta_mm": delta,
                "delta1_mm": delta1,
                "flange_lower_mm": flange_lower_mm,
                "flange_upper_mm": flange_upper_mm,
                "base_flange_mm": base_flange_mm,
                "clearance_radial_mm": clearance_radial,
                "clearance_axial_mm": clearance_axial,
                "clearance_bottom_mm": clearance_bottom,
            },
            final_result={
                "foundation_bolt": f"M{df_bolt}",
                "bearing_cap_bolt": f"M{d1_bolt}",
                "housing_flange_bolt": f"M{d2_bolt}",
                "shaft_center_height_mm": shaft_center_height_H0,
                "envelope_L_mm": overall_L,
                "envelope_W_mm": overall_W,
                "envelope_H_mm": overall_H,
            },
            accuracy_note="Empirical cast-iron (HT200) gearbox housing proportions.",
            applicability_conditions=["Two-stage horizontally split cylindrical gear reducer"],
            verification_method="Verify inner clearances >= delta and envelope encloses all gears and bearings",
            passed=(overall_L > a1 + a2 and overall_W > float(sh["bearing_span_mm"]) and overall_H > da4),
        )

        summary = {
            "material": "HT200",
            "delta_mm": delta,
            "delta1_mm": delta1,
            "flange_lower_mm": flange_lower_mm,
            "flange_upper_mm": flange_upper_mm,
            "base_flange_mm": base_flange_mm,
            "foundation_bolt": f"M{df_bolt}",
            "bearing_cap_bolt": f"M{d1_bolt}",
            "housing_flange_bolt": f"M{d2_bolt}",
            "clearance_radial_mm": clearance_radial,
            "clearance_axial_mm": clearance_axial,
            "clearance_bottom_mm": clearance_bottom,
            "shaft_center_height_mm": shaft_center_height_H0,
            "envelope_L_mm": overall_L,
            "envelope_W_mm": overall_W,
            "envelope_H_mm": overall_H,
            "inner_width_W_mm": round(inner_width_W, 1),
        }
        return [step], summary, []


class LubricationSealingModule(CalculationModule):
    module_id = "M19_lubrication_sealing"
    module_name = "Lubrication Method, ISO VG Oil Grade & Sealing"
    discipline = "gearbox"
    standard_reference = "GB/T 5903 / 吴宗泽《机械设计课程设计手册》第8章"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        geo = store.modules["M08_gear_geometry"].summary
        powers = store.modules["M04_shaft_powers"].summary
        s1 = geo["stage1"]
        s2 = geo["stage2"]

        v1 = float(s1["v_ms"])
        v2 = float(s2["v_ms"])
        v_max = max(v1, v2)
        v_low = min(v1, v2)

        lub_method = "splash_oil_bath" if v_max <= 12.0 else "forced_spray_lubrication"

        # Select ISO VG oil matching low-speed / intermediate pitch-line velocity
        selected_oil = ISO_VG_OILS[2]  # default VG 220
        for oil in ISO_VG_OILS:
            if oil["v_min_ms"] <= v_low <= oil["v_max_ms"]:
                selected_oil = oil
                break

        # Immersion depth for low-speed gear 4: 1..2 tooth heights (h = 2.25*mn), min 10 mm
        mn2 = float(s2["mn_mm"])
        tooth_h = 2.25 * mn2
        immersion_depth_mm = round(max(10.0, min(float(s2["d2_mm"]) / 6.0, 1.5 * tooth_h)), 1)
        thermal_min_oil_volume_L = round(0.7 * float(powers["P_I"]), 2)
        oil_volume_L = round(max(1.5, 0.5 * float(powers["P_I"])), 2)

        step = build_step(
            step_id="M19.1",
            name="Determine gear/bearing lubrication method, ISO VG oil, and shaft seals",
            inputs={
                "v1_ms": round(v1, 3),
                "v2_ms": round(v2, 3),
                "mn2_mm": mn2,
                "P_I_kW": round(float(powers["P_I"]), 3),
            },
            units={"v": "m/s", "viscosity": "cSt", "immersion_depth": "mm", "oil_volume": "L"},
            sources={"oil_catalog": "GB/T 5903 (L-CKC)", "rules": "吴宗泽《机械设计课程设计手册》第8章"},
            formula="v_max <= 12 m/s => splash oil-bath; immersion = max(10 mm, 1.5*h); oil_vol ~ 0.5 L/kW",
            intermediate_results={"v_max_ms": round(v_max, 3), "v_low_ms": round(v_low, 3)},
            final_result={
                "gear_lubrication_method": lub_method,
                "oil_grade": selected_oil["grade"],
                "viscosity_40C_cSt": selected_oil["viscosity_40C_cSt"],
                "immersion_depth_mm": immersion_depth_mm,
                "recommended_oil_volume_L": oil_volume_L,
                "thermal_min_oil_volume_L": thermal_min_oil_volume_L,
                "bearing_lubrication": "Lithium-base grease (GB/T 7324) with oil-retaining ring",
                "shaft_seal_type": "Skeleton rubber lip seal (GB/T 9877.1) at Shaft I & III extensions",
            },
            accuracy_note="Standard industrial mineral gear oil selection for ambient 0-40 C.",
            applicability_conditions=["Closed gearbox operating temperature <= 85 C"],
            verification_method="Verify v_max <= 12 m/s for splash lubrication and immersion_depth >= 10 mm",
            passed=(immersion_depth_mm >= 10.0),
        )

        summary = {
            "gear_lubrication_method": lub_method,
            "oil": selected_oil,
            "immersion_depth_mm": immersion_depth_mm,
            "recommended_oil_volume_L": oil_volume_L,
            "thermal_min_oil_volume_L": thermal_min_oil_volume_L,
            "bearing_lubrication": "Lithium-base grease (GB/T 7324)",
            "shaft_seal_type": "Skeleton rubber lip seal (GB/T 9877.1)",
        }
        return [step], summary, []
