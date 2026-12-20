"""CAD specification builder for the two-stage cylindrical gear reducer."""
from __future__ import annotations

from typing import Any

from shared.schemas import EngineeringDataStore


def build_gearbox_cad_spec(store: EngineeringDataStore) -> dict[str, Any]:
    """Build deterministic `gearbox_cad_spec` dictionary from computed module results."""
    geo = store.modules["M08_gear_geometry"].summary
    sh = store.modules["M11_shaft_design"].summary
    brg = store.modules["M14_bearing_selection"].summary["selected"]
    hs = store.modules["M18_housing_design"].summary

    s1 = geo["stage1"]
    s2 = geo["stage2"]
    a1 = float(geo["a1_mm"])
    a2 = float(geo["a2_mm"])
    x_s1 = float(sh["x_stage1_mm"])
    x_s2 = float(sh["x_stage2_mm"])
    x_bL = float(sh["x_bearing_L_mm"])
    x_bR = float(sh["x_bearing_R_mm"])

    gears = {
        "gear_1": {
            "stage": 1,
            "shaft": "shaft_I",
            "z": int(s1["z1"]),
            "mn": float(s1["mn_mm"]),
            "beta_deg": round(float(s1.get("beta_signed_1_deg", s1["beta_deg"])), 4),
            "helix_hand": s1.get("helix_hand_1", "none"),
            "accuracy_grade": s1.get("inspection_1", {}).get("accuracy_grade", 7),
            "inspection": s1.get("inspection_1", {}),
            "d": round(float(s1["d1_mm"]), 4),
            "da": round(float(s1["da1_mm"]), 4),
            "df": round(float(s1["df1_mm"]), 4),
            "b": float(s1["b1_mm"]),
            "bore_d": float(sh["shaft_I"]["d_gear_mm"]),
            "x_center_mm": round(x_s1, 2),
        },
        "gear_2": {
            "stage": 1,
            "shaft": "shaft_II",
            "z": int(s1["z2"]),
            "mn": float(s1["mn_mm"]),
            "beta_deg": round(float(s1.get("beta_signed_2_deg", -float(s1["beta_deg"]) if float(s1["beta_deg"]) > 0 else 0.0)), 4),
            "helix_hand": s1.get("helix_hand_2", "none"),
            "accuracy_grade": s1.get("inspection_2", {}).get("accuracy_grade", 7),
            "inspection": s1.get("inspection_2", {}),
            "d": round(float(s1["d2_mm"]), 4),
            "da": round(float(s1["da2_mm"]), 4),
            "df": round(float(s1["df2_mm"]), 4),
            "b": float(s1["b2_mm"]),
            "bore_d": float(sh["shaft_II"]["d_gear_mm"]),
            "x_center_mm": round(x_s1, 2),
        },
        "gear_3": {
            "stage": 2,
            "shaft": "shaft_II",
            "z": int(s2["z1"]),
            "mn": float(s2["mn_mm"]),
            "beta_deg": round(float(s2.get("beta_signed_1_deg", -float(s2["beta_deg"]) if float(s2["beta_deg"]) > 0 else 0.0)), 4),
            "helix_hand": s2.get("helix_hand_1", "none"),
            "accuracy_grade": s2.get("inspection_1", {}).get("accuracy_grade", 7),
            "inspection": s2.get("inspection_1", {}),
            "d": round(float(s2["d1_mm"]), 4),
            "da": round(float(s2["da1_mm"]), 4),
            "df": round(float(s2["df1_mm"]), 4),
            "b": float(s2["b1_mm"]),
            "bore_d": float(sh["shaft_II"]["d_gear_mm"]),
            "x_center_mm": round(x_s2, 2),
        },
        "gear_4": {
            "stage": 2,
            "shaft": "shaft_III",
            "z": int(s2["z2"]),
            "mn": float(s2["mn_mm"]),
            "beta_deg": round(float(s2.get("beta_signed_2_deg", float(s2["beta_deg"]))), 4),
            "helix_hand": s2.get("helix_hand_2", "none"),
            "accuracy_grade": s2.get("inspection_2", {}).get("accuracy_grade", 7),
            "inspection": s2.get("inspection_2", {}),
            "d": round(float(s2["d2_mm"]), 4),
            "da": round(float(s2["da2_mm"]), 4),
            "df": round(float(s2["df2_mm"]), 4),
            "b": float(s2["b2_mm"]),
            "bore_d": float(sh["shaft_III"]["d_gear_mm"]),
            "x_center_mm": round(x_s2, 2),
        },
    }

    shafts = {
        "shaft_I": {
            "y_pos_mm": 0.0,
            "z_pos_mm": float(hs["shaft_center_height_mm"]),
            "total_length_mm": float(sh["shaft_I"]["total_length_mm"]),
            "segments": sh["shaft_I"]["segments"],
        },
        "shaft_II": {
            "y_pos_mm": round(a1, 4),
            "z_pos_mm": float(hs["shaft_center_height_mm"]),
            "total_length_mm": float(sh["shaft_II"]["total_length_mm"]),
            "segments": sh["shaft_II"]["segments"],
        },
        "shaft_III": {
            "y_pos_mm": round(a1 + a2, 4),
            "z_pos_mm": float(hs["shaft_center_height_mm"]),
            "total_length_mm": float(sh["shaft_III"]["total_length_mm"]),
            "segments": sh["shaft_III"]["segments"],
        },
    }

    life_eval = store.modules["M15_bearing_life"].summary.get("life_eval", {})
    bearings: dict[str, list[dict[str, Any]]] = {}
    for s_key in ("shaft_I", "shaft_II", "shaft_III"):
        b_info = brg[s_key]
        ax_set = life_eval.get(s_key, {}).get("axial_setting", {})
        common = {
            "designation": b_info["designation"],
            "bearing_type": b_info["type"],
            "d": float(b_info["d_mm"]),
            "D": float(b_info["D_mm"]),
            "B": float(b_info["B_mm"]),
            "arrangement": ax_set.get("arrangement", "face_to_face_X" if b_info["type"] == "tapered_roller" else "two_end_fixed_thermal_clearance"),
            "shim_pack_mm": float(ax_set.get("shim_pack_mm", 0.5)),
            "S0_min": ax_set.get("S0_min"),
        }
        bearings[s_key] = [
            {
                "side": "left",
                **common,
                "x_pos": round(x_bL, 2),
            },
            {
                "side": "right",
                **common,
                "x_pos": round(x_bR, 2),
            },
        ]

    housing = {
        "material": hs["material"],
        "envelope": {
            "L_mm": float(hs["envelope_L_mm"]),
            "W_mm": float(hs["envelope_W_mm"]),
            "H_mm": float(hs["envelope_H_mm"]),
        },
        "delta_mm": float(hs["delta_mm"]),
        "delta1_mm": float(hs["delta1_mm"]),
        "shaft_center_height_mm": float(hs["shaft_center_height_mm"]),
        "bore_positions": {
            "shaft_I": {"y_mm": 0.0, "z_mm": float(hs["shaft_center_height_mm"]), "D_mm": float(brg["shaft_I"]["D_mm"]), "x_L_mm": round(x_bL, 2), "x_R_mm": round(x_bR, 2)},
            "shaft_II": {"y_mm": round(a1, 4), "z_mm": float(hs["shaft_center_height_mm"]), "D_mm": float(brg["shaft_II"]["D_mm"]), "x_L_mm": round(x_bL, 2), "x_R_mm": round(x_bR, 2)},
            "shaft_III": {"y_mm": round(a1 + a2, 4), "z_mm": float(hs["shaft_center_height_mm"]), "D_mm": float(brg["shaft_III"]["D_mm"]), "x_L_mm": round(x_bL, 2), "x_R_mm": round(x_bR, 2)},
        },
    }

    return {
        "schema_version": "1.0",
        "gear_type": geo["gear_type"],
        "a1": round(a1, 4),
        "a2": round(a2, 4),
        "gears": gears,
        "shafts": shafts,
        "bearings": bearings,
        "housing": housing,
    }
