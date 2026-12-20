"""Stage 12A.6: Traceable source registry for materials, catalogs, standards, and safety factors."""
from __future__ import annotations

import re
from typing import Any

from shared.schemas import EngineeringDataStore


def _has_missing_token(value: Any) -> bool:
    if value is None:
        return True
    val_str = str(value)
    if not val_str.strip():
        return True
    return bool(re.search(r"(?<![a-zA-Z_])(?:None|nan|inf)(?![a-zA-Z_])", val_str, flags=re.IGNORECASE))


def _entry(
    key: str,
    category: str,
    value: Any,
    standard_or_source: str,
    notes: str = "",
) -> dict[str, Any]:
    verified = bool(standard_or_source and str(standard_or_source).strip() and not _has_missing_token(value))
    return {
        "key": key,
        "category": category,
        "value": value,
        "standard_or_source": standard_or_source,
        "notes": notes,
        "verified": verified,
    }


def build_source_traceability(store: EngineeringDataStore) -> dict[str, Any]:
    """Build a verifiable traceability table for every material, standard part, coefficient, and allowable stress."""
    mods = store.modules
    m01 = mods["M01_motor_selection"].summary
    m03 = mods["M03_ratio_allocation"].summary
    m07 = mods["M07_gear_material"].summary
    m08 = mods["M08_gear_geometry"].summary
    m11 = mods["M11_shaft_design"].summary
    m13 = mods["M13_shaft_strength"].summary
    m14 = mods["M14_bearing_selection"].summary
    m16 = mods["M16_flat_keys"].summary
    m17 = mods["M17_coupling_selection"].summary
    m18 = mods["M18_housing_design"].summary
    m19 = mods["M19_lubrication_sealing"].summary

    std_ref = store.standard_reference or "GB/T 3480-1997 / 濮良贵《机械设计》第10版"
    entries: list[dict[str, Any]] = []

    # 1. Motor
    motor = m01.get("motor", {})
    entries.append(_entry(
        "motor_selection",
        "standard_part",
        f"{motor.get('model')} ({motor.get('power_kw')} kW, {motor.get('full_load_rpm')} r/min)",
        "GB/T 28575-2012 (YE3系列) & 吴宗泽《机械设计课程设计手册》第5版",
    ))

    # 2. V-belt if present
    vb = m03.get("vbelt")
    if vb:
        ka_val = vb.get("K_A", vb.get("KA"))
        entries.append(_entry(
            "vbelt_drive",
            "standard_part",
            f"{vb.get('belt_type')}型 × {vb.get('z')}根, Ld={vb.get('L_d_mm')} mm, KA={ka_val}",
            "GB/T 11544-2012 & 濮良贵《机械设计》第10版 表8-4~8-9",
        ))

    # 3. Materials & allowable stresses
    pm = m07.get("pinion_material", {})
    gm = m07.get("gear_material", {})
    sm = m11.get("shaft_material", {})
    entries.append(_entry(
        "pinion_material",
        "material",
        f"{pm.get('material')} {pm.get('heat_treatment')} ({pm.get('hbw')} HBW, σHlim={pm.get('sigma_Hlim_MPa')} MPa, σFlim={pm.get('sigma_Flim_MPa')} MPa)",
        "濮良贵《机械设计》第10版 表10-1",
    ))
    entries.append(_entry(
        "gear_material",
        "material",
        f"{gm.get('material')} {gm.get('heat_treatment')} ({gm.get('hbw')} HBW, σHlim={gm.get('sigma_Hlim_MPa')} MPa, σFlim={gm.get('sigma_Flim_MPa')} MPa)",
        "濮良贵《机械设计》第10版 表10-1",
    ))
    entries.append(_entry(
        "shaft_material",
        "material",
        f"{sm.get('material')} {sm.get('heat_treatment')} (σb={sm.get('sigma_b_MPa')} MPa, σ-1={sm.get('sigma_minus1_MPa')} MPa, [σ-1]={sm.get('allowable_bending_MPa')} MPa)",
        "濮良贵《机械设计》第10版 表15-1",
    ))

    # 4. Gear coefficients & inspection
    s1 = m08["stage1"]
    s2 = m08["stage2"]
    f1 = s1.get("factors", {})
    entries.append(_entry(
        "gear_strength_coefficients",
        "design_coefficient",
        f"ZE={f1.get('Z_E')}, KA={f1.get('K_A')}, Kv1={round(float(f1.get('K_V', 1.0)), 3)}, KHβ={f1.get('K_Hbeta')}, KFβ={f1.get('K_Fbeta')}",
        f"{std_ref} & GB/T 1357-2008",
    ))
    entries.append(_entry(
        "gear_precision_inspection",
        "standard",
        f"Grade {s1.get('inspection_1', {}).get('accuracy_grade', 7)} (Wk1={s1.get('inspection_1', {}).get('W_k_mm')} mm, Wk4={s2.get('inspection_2', {}).get('W_k_mm')} mm)",
        s1.get("inspection_1", {}).get("source", "GB/T 10095.1-2008"),
    ))

    # 5. Shaft fatigue factors
    entries.append(_entry(
        "shaft_fatigue_factors",
        "design_coefficient",
        f"S_req=1.5; I轴 S={m13['shaft_I']['S_total']}, II轴 S={m13['shaft_II']['S_total']}, III轴 S={m13['shaft_III']['S_total']}",
        "濮良贵《机械设计》第10版 第15章 附表3-1~3-6",
    ))

    # 6. Bearings
    sel = m14["selected"]
    entries.append(_entry(
        "rolling_bearings",
        "standard_part",
        f"I:{sel['shaft_I']['designation']}, II:{sel['shaft_II']['designation']}, III:{sel['shaft_III']['designation']}",
        "GB/T 276-2013 / GB/T 297-2017 / GB/T 6391-2010 / GB/T 4662-2012",
    ))

    # 7. Flat keys & couplings
    keys = m16.get("keys", {})
    entries.append(_entry(
        "flat_keys_and_allowable",
        "standard_part",
        f"{len(keys)} positions, [σp]=110 MPa",
        "GB/T 1096-2003 & 濮良贵《机械设计》第10版 表6-2",
    ))
    entries.append(_entry(
        "couplings",
        "standard_part",
        f"IN:{m17['input_coupling']['model']}, OUT:{m17['output_coupling']['model']}",
        "GB/T 5014-2003 / GB/T 4323-2002",
    ))

    # 8. Housing, oil & fits
    entries.append(_entry(
        "housing_and_lubrication",
        "material_and_standard",
        f"{m18.get('material', 'HT200')}, {m19.get('oil', {}).get('grade', 'L-CKC')}",
        "GB/T 9439-2010 (HT200) / GB/T 5903-2011 / 吴宗泽《机械设计课程设计手册》第5版 表18-1",
    ))
    entries.append(_entry(
        "fits_and_general_tolerances",
        "standard",
        "Bearing/Hub: H7/k6, Key: N9/h9 & JS9/h9, General: GB/T 1804-m",
        "GB/T 1800.2-2020 & GB/T 1804-2000",
    ))

    missing = [e["key"] for e in entries if not e["verified"]]
    return {
        "version": "1.0",
        "all_sources_verified": (len(missing) == 0),
        "entry_count": len(entries),
        "missing_sources": missing,
        "entries": entries,
    }
