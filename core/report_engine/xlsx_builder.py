"""XLSX multi-sheet engineering summary builder with live Excel formula cross-checks."""
from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

HEADER_FILL = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
HEADER_FONT = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
BODY_FONT = Font(name="Microsoft YaHei", size=10)


def _style_sheet_headers(ws: Any, headers: list[str]) -> None:
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _auto_fit(ws: Any) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_str = str(cell.value or "")
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = min(42, max(12, max_len + 4))


def build_xlsx_bytes(ctx: dict[str, Any]) -> bytes:
    """Build multi-sheet engineering XLSX workbook with live Excel formula cross-checks."""
    wb = Workbook()
    km = ctx["key_metrics"]
    sums = ctx["summaries"]
    m8 = sums["M08"]
    s1 = m8.get("stage1", {})
    s2 = m8.get("stage2", {})

    # Sheet 1: Input & Motor
    ws1 = wb.active
    ws1.title = "Input & Motor"
    _style_sheet_headers(ws1, ["Parameter", "Key", "Value", "Unit"])
    rows_s1 = [
        ("Project ID", "project_id", ctx["project_id"], "-"),
        ("Standard", "standard_reference", ctx["standard_reference"], "-"),
        ("Motor Model", "motor_model", km["motor_model"], "-"),
        ("Motor Rated Power", "power_kw", km["power_kw"], "kW"),
        ("Motor Full-Load Speed", "motor_rpm", km["motor_rpm"], "r/min"),
        ("Working Power P_w", "P_w_kW", km["P_w_kW"], "kW"),
        ("Design Power P_d", "P_d_kW", km["P_d_kW"], "kW"),
        ("Total Efficiency eta", "eta_total", km["eta_total"], "-"),
        ("Total Ratio i_total", "i_total", km["i_total"], "-"),
        ("Stage 1 Ratio i1", "i1", km["i1"], "-"),
        ("Stage 2 Ratio i2", "i2", km["i2"], "-"),
    ]
    for r in rows_s1:
        ws1.append(list(r))
    _auto_fit(ws1)

    # Sheet 2: Gear Parameters
    ws2 = wb.create_sheet("Gear Parameters")
    _style_sheet_headers(ws2, ["Parameter", "Key", "Stage 1", "Stage 2", "Unit"])
    gear_rows = [
        ("Normal Module mn", "mn", s1.get("mn_mm"), s2.get("mn_mm"), "mm"),
        ("Pinion Teeth z1", "z1", s1.get("z1"), s2.get("z1"), "-"),
        ("Gear Teeth z2", "z2", s1.get("z2"), s2.get("z2"), "-"),
        ("Actual Ratio u", "u_actual", s1.get("u_actual"), s2.get("u_actual"), "-"),
        ("Helix Angle beta", "beta_deg", s1.get("beta_deg"), s2.get("beta_deg"), "deg"),
        ("Center Distance a", "a", s1.get("a_mm"), s2.get("a_mm"), "mm"),
        ("Pitch Dia d1", "d1_mm", s1.get("d1_mm"), s2.get("d1_mm"), "mm"),
        ("Pitch Dia d2", "d2_mm", s1.get("d2_mm"), s2.get("d2_mm"), "mm"),
        ("Tip Dia da1", "da1_mm", s1.get("da1_mm"), s2.get("da1_mm"), "mm"),
        ("Tip Dia da2", "da2_mm", s1.get("da2_mm"), s2.get("da2_mm"), "mm"),
        ("Face Width b1", "b1_mm", s1.get("b1_mm"), s2.get("b1_mm"), "mm"),
        ("Face Width b2", "b2_mm", s1.get("b2_mm"), s2.get("b2_mm"), "mm"),
        ("Contact Stress sigma_H", "sigma_H", s1.get("sigma_H"), s2.get("sigma_H"), "MPa"),
        ("Pinion Bending sigma_F1", "sigma_F1", s1.get("sigma_F1"), s2.get("sigma_F1"), "MPa"),
        ("Gear Bending sigma_F2", "sigma_F2", s1.get("sigma_F2"), s2.get("sigma_F2"), "MPa"),
        ("Tangential Force Ft", "Ft_N", s1.get("Ft_N"), s2.get("Ft_N"), "N"),
        ("Radial Force Fr", "Fr_N", s1.get("Fr_N"), s2.get("Fr_N"), "N"),
        ("Axial Force Fa", "Fa_N", s1.get("Fa_N"), s2.get("Fa_N"), "N"),
    ]
    for r in gear_rows:
        ws2.append(list(r))
    _auto_fit(ws2)

    # Sheet 3: Shafts, Bearings & Keys
    ws3 = wb.create_sheet("Shafts, Bearings & Keys")
    _style_sheet_headers(ws3, ["Shaft", "Power (kW)", "Speed (r/min)", "Torque (N·m)", "Bearing", "L10h_min (h)", "S_total", "Passed"])
    m13 = sums["M13"]
    m14_sel = sums["M14"].get("selected", {})
    m14_life = sums["M14"].get("life_eval", {})
    for s_key, p_k, n_k, t_k in (
        ("shaft_I", "P_I", "n_I", "T_I"),
        ("shaft_II", "P_II", "n_II", "T_II"),
        ("shaft_III", "P_III", "n_III", "T_III"),
    ):
        brg = m14_sel.get(s_key, {})
        life = m14_life.get(s_key, {})
        st = m13.get(s_key, {})
        ws3.append([
            s_key,
            km[p_k],
            km[n_k],
            km[t_k],
            brg.get("designation", "-"),
            life.get("L10h_min_h", 0.0),
            st.get("S_total", 0.0),
            bool(st.get("passed", True) and life.get("passed", True)),
        ])

    ws3.append([])
    ws3.append(["Key Location", "Designation", "d (mm)", "l_eff (mm)", "sigma_p (MPa)", "Allowable (MPa)", "Passed"])
    for k_name, kd in sums["M16"].get("keys", {}).items():
        ws3.append([
            k_name,
            kd.get("designation", "-"),
            kd.get("d_mm", 0.0),
            kd.get("l_eff_mm", 0.0),
            kd.get("sigma_p_MPa", 0.0),
            kd.get("allowable_MPa", 0.0),
            bool(kd.get("passed", True)),
        ])
    _auto_fit(ws3)

    # Sheet 4: BOM & Housing
    ws4 = wb.create_sheet("BOM & Housing")
    _style_sheet_headers(ws4, ["Item", "Specification / Material", "Quantity / Value", "Unit"])
    m18 = sums["M18"]
    m19 = sums["M19"]
    m17 = sums["M17"]
    bom_rows = [
        ("Motor", km["motor_model"], 1, "pcs"),
        ("Housing", m18.get("material", "HT200"), f"{m18.get('envelope_L_mm')}x{m18.get('envelope_W_mm')}x{m18.get('envelope_H_mm')}", "mm"),
        ("Wall Thickness delta", "Cast Iron", m18.get("delta_mm"), "mm"),
        ("Shaft Center Height", "Housing", m18.get("shaft_center_height_mm"), "mm"),
        ("Input Coupling", m17.get("input_coupling", {}).get("model", "-"), 1, "pcs"),
        ("Output Coupling", m17.get("output_coupling", {}).get("model", "-"), 1, "pcs"),
        ("Lubrication Oil", m19.get("oil", {}).get("grade", "-"), m19.get("recommended_oil_volume_L"), "L"),
        ("Foundation Bolts", m18.get("foundation_bolt", "-"), 4, "pcs"),
    ]
    for r in bom_rows:
        ws4.append(list(r))
    _auto_fit(ws4)

    # Sheet 5: Formula Cross-Checks (live Excel formulas!)
    ws5 = wb.create_sheet("Formula Cross-Checks")
    _style_sheet_headers(ws5, ["Check Name", "Input A", "Input B", "Reported Value", "Excel Formula Value", "Rel Error"])
    # Row 2: T_I = 9550 * P_I / n_I
    ws5.append(["Torque T_I (Nm)", km["P_I"], km["n_I"], km["T_I"], "=9550*B2/C2", "=ABS(D2-E2)/MAX(1E-9,ABS(E2))"])
    # Row 3: T_II = 9550 * P_II / n_II
    ws5.append(["Torque T_II (Nm)", km["P_II"], km["n_II"], km["T_II"], "=9550*B3/C3", "=ABS(D3-E3)/MAX(1E-9,ABS(E3))"])
    # Row 4: T_III = 9550 * P_III / n_III
    ws5.append(["Torque T_III (Nm)", km["P_III"], km["n_III"], km["T_III"], "=9550*B4/C4", "=ABS(D4-E4)/MAX(1E-9,ABS(E4))"])
    # Row 5: Total ratio i_total = i1 * i2
    ws5.append(["Total Ratio i_total", km["i1"], km["i2"], km["i_total"], "=B5*C5", "=ABS(D5-E5)/MAX(1E-9,ABS(E5))"])
    # Row 6: Stage 1 center distance a1 = mn * (z1 + z2) / (2 * cos(beta))
    ws5.append([
        "Center Distance a1 (mm)",
        "='Gear Parameters'!C2",
        "='Gear Parameters'!C3+'Gear Parameters'!C4",
        "='Gear Parameters'!C7",
        "=B6*C6/(2*COS(RADIANS('Gear Parameters'!C6)))",
        "=ABS(D6-E6)/MAX(1E-9,ABS(E6))",
    ])
    # Row 7: Stage 2 center distance a2
    ws5.append([
        "Center Distance a2 (mm)",
        "='Gear Parameters'!D2",
        "='Gear Parameters'!D3+'Gear Parameters'!D4",
        "='Gear Parameters'!D7",
        "=B7*C7/(2*COS(RADIANS('Gear Parameters'!D6)))",
        "=ABS(D7-E7)/MAX(1E-9,ABS(E7))",
    ])
    _auto_fit(ws5)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
