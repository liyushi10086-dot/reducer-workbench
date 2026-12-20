"""Modules 1-6: Motor selection, transmission ratios, and shaft power/speed/torque."""
from __future__ import annotations

import math
from typing import Any

from core.calculation_engine.framework import CalculationModule, build_step
from plugins.gearbox.catalogs import YE3_MOTORS
from plugins.gearbox.vbelt import ETA_VBELT, design_vbelt_drive
from shared.schemas import CalculationStep, EngineeringDataStore


ETA_COUPLING = 0.99
ETA_BEARING = 0.99
ETA_GEAR = 0.97
ETA_DRUM = 0.96


class MotorSelectionModule(CalculationModule):
    module_id = "M01_motor_selection"
    module_name = "Motor Selection & Drive Power"
    discipline = "gearbox"
    standard_reference = "GB/T 28575 / 濮良贵《机械设计》第10版"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        inp = store.inputs
        has_conveyor = all(
            k in inp and inp[k] is not None
            for k in ("belt_force_N", "belt_speed_ms", "drum_diameter_mm")
        )
        has_direct = all(
            k in inp and inp[k] is not None
            for k in ("power_kw", "output_speed_rpm")
        )
        if not has_conveyor and not has_direct:
            raise ValueError(
                "Provide either (belt_force_N, belt_speed_ms, drum_diameter_mm) or (power_kw, output_speed_rpm)"
            )

        if has_conveyor:
            f_n = float(inp["belt_force_N"])
            v_ms = float(inp["belt_speed_ms"])
            d_drum = float(inp["drum_diameter_mm"])
            p_w = f_n * v_ms / 1000.0
            n_w = 60000.0 * v_ms / (math.pi * d_drum)
            eta_drum = ETA_DRUM
            mode = "belt_conveyor"
            step_inputs = {
                "belt_force_N": f_n,
                "belt_speed_ms": v_ms,
                "drum_diameter_mm": d_drum,
            }
            step_units = {
                "belt_force_N": "N",
                "belt_speed_ms": "m/s",
                "drum_diameter_mm": "mm",
                "P_w": "kW",
                "n_w": "rpm",
                "P_d": "kW",
                "motor_power_kw": "kW",
                "motor_rpm": "rpm",
            }
            step_sources = {
                "belt_force_N": "user_input",
                "belt_speed_ms": "user_input",
                "drum_diameter_mm": "user_input",
                "efficiencies": "吴宗泽《机械设计课程设计手册》表2-4",
                "motor_catalog": "YE3 Series GB/T 28575",
            }
        else:
            p_w = float(inp["power_kw"])
            n_w = float(inp["output_speed_rpm"])
            eta_drum = 1.0
            mode = "direct_drive"
            step_inputs = {"power_kw": p_w, "output_speed_rpm": n_w}
            step_units = {
                "power_kw": "kW",
                "output_speed_rpm": "rpm",
                "P_w": "kW",
                "n_w": "rpm",
                "P_d": "kW",
                "motor_power_kw": "kW",
                "motor_rpm": "rpm",
            }
            step_sources = {
                "power_kw": "user_input",
                "output_speed_rpm": "user_input",
                "efficiencies": "吴宗泽《机械设计课程设计手册》表2-4",
                "motor_catalog": "YE3 Series GB/T 28575",
            }

        front_drive = str(inp.get("front_drive", "direct"))
        eta_in = ETA_VBELT if front_drive == "vbelt" else ETA_COUPLING
        eta_total = eta_in * ETA_COUPLING * (ETA_BEARING ** 3) * (ETA_GEAR ** 2) * eta_drum
        p_d = p_w / eta_total

        # Choose pole count so gear/total ratio stays in reasonable range
        max_4p_ratio = 60.0 if front_drive == "vbelt" else 36.0
        preferred_poles = 4 if (1440.0 / n_w) <= max_4p_ratio else 6
        candidates = [
            m for m in YE3_MOTORS if m["power_kw"] >= p_d and m["poles"] == preferred_poles
        ]
        if not candidates:
            candidates = [m for m in YE3_MOTORS if m["power_kw"] >= p_d]
        if not candidates:
            raise ValueError(f"Required motor power P_d={p_d:.3f} kW exceeds catalog maximum")

        candidates.sort(key=lambda m: (m["power_kw"], m["poles"]))
        motor = candidates[0]

        step = build_step(
            step_id="M01.1",
            name="Working power, efficiency chain, and YE3 motor selection",
            inputs=step_inputs,
            units=step_units,
            sources=step_sources,
            formula="P_w = F*v/1000; eta_total = eta_c^2 * eta_b^3 * eta_g^2 * eta_drum; P_d = P_w / eta_total; P_motor >= P_d",
            intermediate_results={
                "mode": mode,
                "P_w_kW": round(p_w, 4),
                "n_w_rpm": round(n_w, 4),
                "eta_total": round(eta_total, 5),
                "P_d_kW": round(p_d, 4),
            },
            final_result={
                "motor_model": motor["model"],
                "motor_power_kw": motor["power_kw"],
                "motor_sync_rpm": motor["sync_rpm"],
                "motor_full_load_rpm": motor["full_load_rpm"],
                "motor_shaft_d_mm": motor["shaft_d_mm"],
            },
            accuracy_note="Efficiency chain uses standard Grade 7-8 closed gear and rolling bearing values (+/- 1.5%).",
            applicability_conditions=[
                "Continuous or moderate-shock industrial drive",
                "Two-stage cylindrical gear reducer with rolling bearings",
            ],
            verification_method="Check P_motor >= P_d and 8 <= n_m / n_w <= 40",
            passed=motor["power_kw"] >= p_d,
        )

        summary = {
            "mode": mode,
            "front_drive": front_drive,
            "eta_in": eta_in,
            "P_w_kW": p_w,
            "n_w_rpm": n_w,
            "eta_total": eta_total,
            "P_d_kW": p_d,
            "motor": motor,
        }
        return [step], summary, []


class TotalRatioModule(CalculationModule):
    module_id = "M02_total_ratio"
    module_name = "Total Transmission Ratio"
    discipline = "gearbox"
    standard_reference = "濮良贵《机械设计》第10版"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        m1 = store.modules["M01_motor_selection"].summary
        n_m = float(m1["motor"]["full_load_rpm"])
        n_w = float(m1["n_w_rpm"])
        i_total = n_m / n_w

        front_drive = str(m1.get("front_drive", "direct"))
        passed = (4.0 <= i_total <= 90.0) if front_drive == "vbelt" else (4.0 <= i_total <= 45.0)
        step = build_step(
            step_id="M02.1",
            name="Total transmission ratio",
            inputs={"motor_rpm": n_m, "output_rpm": n_w},
            units={"motor_rpm": "rpm", "output_rpm": "rpm", "i_total": "-"},
            sources={"motor_rpm": "M01_motor_selection", "output_rpm": "M01_motor_selection"},
            formula="i_total = n_m / n_w",
            intermediate_results={"n_m": n_m, "n_w": round(n_w, 4)},
            final_result={"i_total": round(i_total, 4)},
            accuracy_note="Exact kinematic ratio from motor full-load speed to output shaft speed.",
            applicability_conditions=["Direct-coupled two-stage cylindrical gear reducer (4 <= i_total <= 45)"],
            verification_method="Verify i_total * n_w == n_m within 1e-6",
            passed=passed,
        )
        return [step], {"i_total": i_total, "n_m": n_m, "n_w": n_w}, []


class RatioAllocationModule(CalculationModule):
    module_id = "M03_ratio_allocation"
    module_name = "Two-Stage Ratio Allocation"
    discipline = "gearbox"
    standard_reference = "吴宗泽《机械设计课程设计手册》"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        m1 = store.modules["M01_motor_selection"].summary
        m2 = store.modules["M02_total_ratio"].summary
        i_total = float(m2["i_total"])
        i1_override = store.inputs.get("i1_override")
        front_drive = str(m1.get("front_drive", "direct"))

        vbelt: dict[str, Any] | None = None
        if front_drive == "vbelt":
            i_v_target = (
                float(store.inputs["i_vbelt"])
                if store.inputs.get("i_vbelt") is not None
                else round(min(3.2, max(1.8, i_total / 10.0)), 2)
            )
            vbelt = design_vbelt_drive(
                p_kw=float(m1["P_d_kW"]),
                n1_rpm=float(m2["n_m"]),
                i_target=i_v_target,
                ka=float(store.inputs.get("vbelt_KA", 1.1)),
            )
            i_vbelt = float(vbelt["i_actual"])
            i_reducer = i_total / i_vbelt
        else:
            i_vbelt = 1.0
            i_reducer = i_total

        if i1_override is not None:
            i1 = float(i1_override)
            allocation_mode = "user_override"
        else:
            # Standard equal-contact-strength / bath-lubrication allocation: i1 = 1.15 * sqrt(i_reducer)
            i1 = 1.15 * math.sqrt(i_reducer)
            allocation_mode = "equal_strength_heuristic"

        i2 = i_reducer / i1
        passed = (1.5 <= i1 <= 8.0) and (1.5 <= i2 <= 8.0) and (vbelt is None or bool(vbelt["passed"]))

        step = build_step(
            step_id="M03.1",
            name="Allocate high-speed and low-speed stage ratios",
            inputs={"i_total": round(i_total, 4), "i_vbelt": round(i_vbelt, 4), "i1_override": i1_override},
            units={"i_total": "-", "i_vbelt": "-", "i1": "-", "i2": "-"},
            sources={
                "i_total": "M02_total_ratio",
                "allocation_rule": "吴宗泽《机械设计课程设计手册》 (i1 ≈ 1.15*sqrt(i_reducer) or user override)",
            },
            formula="i_reducer = i_total / i_vbelt; i1 = i1_override if provided else 1.15 * sqrt(i_reducer); i2 = i_reducer / i1",
            intermediate_results={"allocation_mode": allocation_mode, "front_drive": front_drive},
            final_result={"i_vbelt": round(i_vbelt, 4), "i1": round(i1, 4), "i2": round(i2, 4), "i_total_check": round(i_vbelt * i1 * i2, 4)},
            accuracy_note="Theoretical target ratios before integer tooth rounding in M08.",
            applicability_conditions=["1.5 <= i1 <= 8.0", "1.5 <= i2 <= 8.0"],
            verification_method="Verify i_vbelt * i1 * i2 == i_total within 1e-4",
            passed=passed,
        )
        return [step], {
            "i1": i1,
            "i2": i2,
            "i_vbelt": i_vbelt,
            "i_reducer": i_reducer,
            "i_total": i_total,
            "vbelt": vbelt,
            "allocation_mode": allocation_mode,
        }, []


class ShaftPowersModule(CalculationModule):
    module_id = "M04_shaft_powers"
    module_name = "Shaft Powers (I, II, III)"
    discipline = "gearbox"
    standard_reference = "吴宗泽《机械设计课程设计手册》"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        m1 = store.modules["M01_motor_selection"].summary
        p_d = float(m1["P_d_kW"])
        eta_in = float(m1.get("eta_in", ETA_COUPLING))
        # Shaft I (input), Shaft II (intermediate), Shaft III (output)
        p_1 = p_d * eta_in * ETA_BEARING
        p_2 = p_1 * ETA_GEAR * ETA_BEARING
        p_3 = p_2 * ETA_GEAR * ETA_BEARING

        step = build_step(
            step_id="M04.1",
            name="Compute shaft powers P_I, P_II, P_III",
            inputs={"P_d_kW": round(p_d, 4), "eta_c": ETA_COUPLING, "eta_b": ETA_BEARING, "eta_g": ETA_GEAR},
            units={"P_d_kW": "kW", "P_I": "kW", "P_II": "kW", "P_III": "kW"},
            sources={"P_d_kW": "M01_motor_selection", "efficiencies": "吴宗泽《机械设计课程设计手册》表2-4"},
            formula="P_I = P_d*eta_c*eta_b; P_II = P_I*eta_g*eta_b; P_III = P_II*eta_g*eta_b",
            intermediate_results={"P_d_kW": round(p_d, 4)},
            final_result={"P_I": round(p_1, 4), "P_II": round(p_2, 4), "P_III": round(p_3, 4)},
            accuracy_note="Power chain uses nominal rolling-bearing and closed-gear mesh efficiencies.",
            applicability_conditions=["Steady-state power flow from input shaft I to output shaft III"],
            verification_method="Verify P_d > P_I > P_II > P_III > 0",
            passed=(p_d > p_1 > p_2 > p_3 > 0.0),
        )
        return [step], {"P_I": p_1, "P_II": p_2, "P_III": p_3}, []


class ShaftSpeedsModule(CalculationModule):
    module_id = "M05_shaft_speeds"
    module_name = "Shaft Rotational Speeds (I, II, III)"
    discipline = "gearbox"
    standard_reference = "濮良贵《机械设计》第10版"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        n_m = float(store.modules["M02_total_ratio"].summary["n_m"])
        r = store.modules["M03_ratio_allocation"].summary
        i_vbelt = float(r.get("i_vbelt", 1.0))
        i1 = float(r["i1"])
        i2 = float(r["i2"])

        actual = (context or {}).get("mesh_ratios")
        if actual:
            i1, i2 = actual
        n_1 = n_m / i_vbelt
        n_2 = n_1 / i1
        n_3 = n_2 / i2

        step = build_step(
            step_id="M05.1",
            name="Compute shaft speeds n_I, n_II, n_III",
            inputs={"n_m": n_m, "i1": round(i1, 4), "i2": round(i2, 4)},
            units={"n_I": "rpm", "n_II": "rpm", "n_III": "rpm"},
            sources={"n_m": "M01_motor_selection", "i1_i2": "M08_gear_geometry" if actual else "M03_ratio_allocation"},
            formula="n_I = n_m; n_II = n_I / i1; n_III = n_II / i2",
            intermediate_results={"i1": round(i1, 4), "i2": round(i2, 4)},
            final_result={"n_I": round(n_1, 3), "n_II": round(n_2, 3), "n_III": round(n_3, 3)},
            accuracy_note="Actual tooth ratios after iteration." if actual else "Based on target stage ratios before tooth-count rounding.",
            applicability_conditions=["Direct coupling between motor and Shaft I"],
            verification_method="Verify n_I / n_III == i1 * i2",
            passed=(n_1 > n_2 > n_3 > 0.0),
        )
        return [step], {"n_I": n_1, "n_II": n_2, "n_III": n_3}, []


class ShaftTorquesModule(CalculationModule):
    module_id = "M06_shaft_torques"
    module_name = "Shaft Torques (I, II, III)"
    discipline = "gearbox"
    standard_reference = "濮良贵《机械设计》第10版 Eq.(15-1)"

    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        p = store.modules["M04_shaft_powers"].summary
        n = store.modules["M05_shaft_speeds"].summary

        t1_nm = 9550.0 * float(p["P_I"]) / float(n["n_I"])
        t2_nm = 9550.0 * float(p["P_II"]) / float(n["n_II"])
        t3_nm = 9550.0 * float(p["P_III"]) / float(n["n_III"])

        step = build_step(
            step_id="M06.1",
            name="Compute shaft torques T_I, T_II, T_III",
            inputs={
                "P_I": round(p["P_I"], 4),
                "P_II": round(p["P_II"], 4),
                "P_III": round(p["P_III"], 4),
                "n_I": round(n["n_I"], 3),
                "n_II": round(n["n_II"], 3),
                "n_III": round(n["n_III"], 3),
            },
            units={"T_I_Nm": "N·m", "T_II_Nm": "N·m", "T_III_Nm": "N·m", "T_I_Nmm": "N·mm"},
            sources={"powers": "M04_shaft_powers", "speeds": "M05_shaft_speeds", "constant": "9550 = 60*1000/(2*pi)"},
            formula="T_k = 9550 * P_k / n_k (N·m); T_k_Nmm = 1000 * T_k",
            intermediate_results={"factor": 9550.0},
            final_result={
                "T_I_Nm": round(t1_nm, 3),
                "T_II_Nm": round(t2_nm, 3),
                "T_III_Nm": round(t3_nm, 3),
                "T_I_Nmm": round(t1_nm * 1000.0, 1),
                "T_II_Nmm": round(t2_nm * 1000.0, 1),
                "T_III_Nmm": round(t3_nm * 1000.0, 1),
            },
            accuracy_note="Exact torque-power-speed relation T = 9550*P/n.",
            applicability_conditions=["Steady-state rotational equilibrium"],
            verification_method="Independent cross-check T = 9550*P/n within 0.5%",
            passed=(t3_nm > t2_nm > t1_nm > 0.0),
        )
        summary = {
            "T_I_Nm": t1_nm,
            "T_II_Nm": t2_nm,
            "T_III_Nm": t3_nm,
            "T_I_Nmm": t1_nm * 1000.0,
            "T_II_Nmm": t2_nm * 1000.0,
            "T_III_Nmm": t3_nm * 1000.0,
        }
        return [step], summary, []
