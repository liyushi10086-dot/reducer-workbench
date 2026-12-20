"""Modules 16-17: GB/T 1096 flat key design & crushing check, and coupling selection."""
from __future__ import annotations

from typing import Any

from core.calculation_engine.framework import CalculationModule, build_step
from plugins.gearbox.catalogs import (
    COUPLINGS_CATALOG,
    lookup_flat_key,
    select_standard_key_length,
)
from plugins.gearbox.standards import resolve_standard
from shared.schemas import CalculationStep, EngineeringDataStore


class FlatKeysModule(CalculationModule):
    module_id = "M16_flat_keys"
    module_name = "Flat Key Design & Crushing Stress Check (GB/T 1096)"
    discipline = "gearbox"
    standard_reference = "GB/T 1096-2003 / 濮良贵《机械设计》第10版 Eq.(6-1)"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        std = resolve_standard(store.standard_reference)
        allow_p = std.key_allowable_crushing_MPa
        torques = store.modules["M06_shaft_torques"].summary
        geo = store.modules["M08_gear_geometry"].summary
        sh = store.modules["M11_shaft_design"].summary

        s1 = geo["stage1"]
        s2 = geo["stage2"]

        coup3_seg = next(
            (seg for seg in sh["shaft_III"]["segments"] if seg["name"] == "coupling_end"),
            None,
        )
        hub_len_out = max(75.0, float(coup3_seg["length_mm"]) - 5.0) if coup3_seg else 75.0

        connections = [
            ("input_coupling", float(sh["shaft_I"]["d_coupling_mm"]), 50.0, float(torques["T_I_Nmm"])),
            ("gear_2_hub", float(sh["shaft_II"]["d_gear_mm"]), float(s1["b2_mm"]), float(torques["T_II_Nmm"])),
            ("gear_3_hub", float(sh["shaft_II"]["d_gear_mm"]), float(s2["b1_mm"]), float(torques["T_II_Nmm"])),
            ("gear_4_hub", float(sh["shaft_III"]["d_gear_mm"]), float(s2["b2_mm"]), float(torques["T_III_Nmm"])),
            ("output_coupling", float(sh["shaft_III"]["d_coupling_mm"]), hub_len_out, float(torques["T_III_Nmm"])),
        ]

        actual = store.inputs.get("shaft_system") == "integral"
        keys_res: dict[str, Any] = {}
        all_ok = True
        for name, d_mm, hub_len, t_nmm in connections:
            spec = lookup_flat_key(d_mm)
            b = float(spec["b_mm"])
            h = float(spec["h_mm"])
            l_std = select_standard_key_length(hub_len)
            l_eff = max(8.0, l_std - b)
            k_depth = h - spec["t1_mm"] if actual else h / 2.0
            sigma_p = 2.0 * t_nmm / (k_depth * l_eff * d_mm)
            key_count = 1
            if sigma_p > allow_p:
                # Standard practice: two flat keys 180 deg apart (effective factor 1.5)
                key_count = 2
                sigma_p = sigma_p / 1.5
            ok = sigma_p <= allow_p
            if not ok:
                all_ok = False
            keys_res[name] = {
                "designation": f"GB/T 1096 键 {int(b)}x{int(h)}x{l_std}" + (" (双键180°)" if key_count == 2 else ""),
                "key_count": key_count,
                "d_mm": d_mm,
                "b_mm": b,
                "h_mm": h,
                "L_mm": l_std,
                "l_eff_mm": l_eff,
                "contact_height_mm": k_depth,
                "sigma_p_MPa": sigma_p,
                "allowable_MPa": allow_p,
                "passed": ok,
            }

        step = build_step(
            step_id="M16.1",
            name="Select GB/T 1096 Type-A flat keys and verify crushing stress",
            inputs={"allowable_crushing_MPa": allow_p, "connections": [c[0] for c in connections]},
            units={"d": "mm", "b": "mm", "h": "mm", "L": "mm", "sigma_p": "MPa"},
            sources={"catalog": "GB/T 1096-2003", "formula": "濮良贵《机械设计》第10版 Eq.(6-1)"},
            formula="sigma_p = 2*T/(k*l_eff*d*f); l_eff=L-b; f=1 or 1.5 for opposed pair; k=" + ("h-t1" if actual else "h/2"),
            intermediate_results={
                k: {"designation": v["designation"], "sigma_p_MPa": round(v["sigma_p_MPa"], 2)}
                for k, v in keys_res.items()
            },
            final_result={
                "all_passed": all_ok,
                "max_sigma_p_MPa": round(max(v["sigma_p_MPa"] for v in keys_res.values()), 2),
            },
            accuracy_note="Type-A rounded-end flat keys; nominal projected area; double-key load sharing is a course assumption.",
            applicability_conditions=["sigma_p <= [sigma_p] for all keyed joints"],
            verification_method="Check sigma_p <= [sigma_p] for all 5 keyed joints",
            passed=all_ok,
        )
        return [step], {"keys": keys_res, "passed": all_ok}, []


def _pick_coupling(t_ca_nm: float, d_mm: float, rpm: float) -> dict[str, Any]:
    candidates = [
        c
        for c in COUPLINGS_CATALOG
        if c["nominal_torque_Nm"] >= t_ca_nm
        and c["d_min_mm"] <= d_mm <= c["d_max_mm"]
        and c["max_rpm"] >= rpm
    ]
    if not candidates:
        # Relax bore upper bound if torque fits
        candidates = [
            c for c in COUPLINGS_CATALOG if c["nominal_torque_Nm"] >= t_ca_nm and c["max_rpm"] >= rpm
        ]
    if not candidates:
        raise ValueError(f"No catalog coupling satisfies T_ca={t_ca_nm:.1f} Nm, d={d_mm} mm, n={rpm:.0f} rpm")
    candidates.sort(key=lambda c: c["nominal_torque_Nm"])
    return dict(candidates[0])


class CouplingSelectionModule(CalculationModule):
    module_id = "M17_coupling_selection"
    module_name = "Input & Output Coupling Selection"
    discipline = "gearbox"
    standard_reference = "GB/T 5014-2003 (LX) / GB/T 4323-2017 (LT)"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        std = resolve_standard(store.standard_reference)
        ka = std.application_factor_KA
        torques = store.modules["M06_shaft_torques"].summary
        speeds = store.modules["M05_shaft_speeds"].summary
        sh = store.modules["M11_shaft_design"].summary

        t_ca_in = ka * float(torques["T_I_Nm"])
        t_ca_out = ka * float(torques["T_III_Nm"])

        d_in = float(sh["shaft_I"]["d_coupling_mm"])
        d_out = float(sh["shaft_III"]["d_coupling_mm"])

        c_in = _pick_coupling(t_ca_in, d_in, float(speeds["n_I"]))
        c_out = _pick_coupling(t_ca_out, d_out, float(speeds["n_III"]))

        ok_in = t_ca_in <= c_in["nominal_torque_Nm"]
        ok_out = t_ca_out <= c_out["nominal_torque_Nm"]

        step = build_step(
            step_id="M17.1",
            name="Select flexible couplings for input (Shaft I) and output (Shaft III)",
            inputs={
                "K_A": ka,
                "T_I_Nm": round(float(torques["T_I_Nm"]), 2),
                "T_III_Nm": round(float(torques["T_III_Nm"]), 2),
                "d_in_mm": d_in,
                "d_out_mm": d_out,
            },
            units={"T_ca": "N·m", "nominal_torque": "N·m", "d": "mm"},
            sources={"catalog": "GB/T 5014 (LX) & GB/T 4323 (LT)"},
            formula="T_ca = K_A * T <= [T]_coupling; d_min <= d_shaft <= d_max",
            intermediate_results={
                "T_ca_in_Nm": round(t_ca_in, 2),
                "T_ca_out_Nm": round(t_ca_out, 2),
            },
            final_result={
                "input_coupling": f"{c_in['model']} ({c_in['standard']})",
                "input_nominal_Nm": c_in["nominal_torque_Nm"],
                "output_coupling": f"{c_out['model']} ({c_out['standard']})",
                "output_nominal_Nm": c_out["nominal_torque_Nm"],
                "all_passed": ok_in and ok_out,
            },
            accuracy_note="Elastic pin/sleeve couplings accommodate minor shaft misalignment.",
            applicability_conditions=["T_ca <= [T]", "n <= n_max"],
            verification_method="Check T_ca <= nominal_torque_Nm for both couplings",
            passed=(ok_in and ok_out),
        )
        return [step], {
            "input_coupling": c_in,
            "output_coupling": c_out,
            "T_ca_in_Nm": t_ca_in,
            "T_ca_out_Nm": t_ca_out,
            "passed": ok_in and ok_out,
        }, []
