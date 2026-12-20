"""Shared table & text builders for DOCX, PDF, and Markdown report deliverables."""
from __future__ import annotations

from typing import Any


def fmt(val: Any, digits: int = 3) -> str:
    """Format numeric or string values consistently across all report formats."""
    if val is None:
        return "-"
    if isinstance(val, bool):
        return "通过" if val else "未通过"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if abs(val) >= 10000:
            return f"{val:.1f}"
        if abs(val) >= 100:
            return f"{val:.2f}"
        return f"{val:.{digits}f}"
    return str(val)


def build_design_conditions_rows(ctx: dict[str, Any]) -> list[list[str]]:
    inp = ctx["inputs"]
    rows = [["参数名称", "数值", "单位", "数据来源"]]
    mapping = [
        ("运输带拉力 F", inp.get("belt_force_N"), "N"),
        ("运输带速度 v", inp.get("belt_speed_ms"), "m/s"),
        ("滚筒直径 D", inp.get("drum_diameter_mm"), "mm"),
        ("输入功率 P_in", inp.get("power_kw"), "kW"),
        ("输出转速 n_out", inp.get("output_speed_rpm"), "r/min"),
        ("设计寿命 L_h", inp.get("service_life_h"), "h"),
        ("齿轮类型", inp.get("gear_type", "helical"), "-"),
        ("螺旋角 β (初选)", inp.get("helix_angle_deg"), "°"),
        ("小齿轮材料", inp.get("pinion_material"), "-"),
        ("大齿轮材料", inp.get("gear_material"), "-"),
        ("传动轴材料", inp.get("shaft_material"), "-"),
    ]
    origin = ctx.get("data_origin", "COMPUTED")
    for name, val, unit in mapping:
        if val is not None:
            rows.append([name, fmt(val), unit, origin])
    return rows


def build_drive_train_rows(ctx: dict[str, Any]) -> list[list[str]]:
    km = ctx["key_metrics"]
    return [
        ["轴号 / 参数", "功率 P (kW)", "转速 n (r/min)", "转矩 T (N·m)", "备注"],
        ["电动机轴", fmt(km["P_d_kW"]), fmt(km["motor_rpm"], 1), "-", f"{km['motor_model']} ({fmt(km['power_kw'], 1)} kW)"],
        ["I 轴 (高速轴)", fmt(km["P_I"]), fmt(km["n_I"], 2), fmt(km["T_I"]), f"i1 = {fmt(km['i1'], 4)}"],
        ["II 轴 (中间轴)", fmt(km["P_II"]), fmt(km["n_II"], 2), fmt(km["T_II"]), f"i2 = {fmt(km['i2'], 4)}"],
        ["III 轴 (低速轴)", fmt(km["P_III"]), fmt(km["n_III"], 2), fmt(km["T_III"]), f"i_total = {fmt(km['i_total'], 4)}"],
    ]


def build_vbelt_rows(ctx: dict[str, Any]) -> list[list[str]]:
    vb = ctx["summaries"]["M03"].get("vbelt")
    if not vb:
        return []
    ka = vb.get("K_A", vb.get("KA"))
    # Keep two decimal places for standard values, without rounding away a specified KA.
    ka_text = fmt(ka, 2)
    if isinstance(ka, float) and float(ka_text) != ka:
        ka_text = str(ka)
    return [
        ["V带参数", "计算结果", "单位 / 说明"],
        ["V带型号与根数", f"{vb.get('belt_type', '-')} 型 × {vb.get('z', '-')} 根", "GB/T 11544"],
        ["工况系数 KA", ka_text, "-"],
        ["小/大带轮基准直径 dd1 / dd2", f"{fmt(vb.get('d_d1_mm'), 1)} / {fmt(vb.get('d_d2_mm'), 1)}", "mm"],
        ["实际传动比 i_vbelt", fmt(vb.get("i_actual"), 4), "-"],
        ["带速 v", fmt(vb.get("v_ms"), 2), "m/s (5~25 m/s)"],
        ["基准带长 Ld / 中心距 a", f"{fmt(vb.get('L_d_mm'), 1)} / {fmt(vb.get('a_mm'), 1)}", "mm"],
        ["小带轮包角 α1", fmt(vb.get("alpha1_deg"), 1), "° (>= 120°)"],
        ["压轴力 Fp", fmt(vb.get("Fp_N"), 1), "N"],
    ]


def build_gear_geometry_rows(ctx: dict[str, Any]) -> list[list[str]]:
    m8 = ctx["summaries"]["M08"]
    s1 = m8.get("stage1", {})
    s2 = m8.get("stage2", {})
    i1 = s1.get("inspection_1", {})
    i2 = s1.get("inspection_2", {})
    i3 = s2.get("inspection_1", {})
    i4 = s2.get("inspection_2", {})
    hand_cn = {"RH": "右旋", "LH": "左旋", "none": "直齿"}
    h1 = f"{hand_cn.get(s1.get('helix_hand_1', 'none'), '直齿')}/{hand_cn.get(s1.get('helix_hand_2', 'none'), '直齿')}"
    h2 = f"{hand_cn.get(s2.get('helix_hand_1', 'none'), '直齿')}/{hand_cn.get(s2.get('helix_hand_2', 'none'), '直齿')}"
    return [
        ["参数", "第一级 (高速级)", "第二级 (低速级)", "单位"],
        ["法向模数 mn", fmt(s1.get("mn_mm"), 2), fmt(s2.get("mn_mm"), 2), "mm"],
        ["齿数 z1 / z2", f"{fmt(s1.get('z1'))} / {fmt(s1.get('z2'))}", f"{fmt(s2.get('z1'))} / {fmt(s2.get('z2'))}", "-"],
        ["实际传动比 u", fmt(s1.get("u_actual"), 4), fmt(s2.get("u_actual"), 4), "-"],
        ["螺旋角 β / 旋向 (小/大)", f"{fmt(s1.get('beta_deg'), 3)}° ({h1})", f"{fmt(s2.get('beta_deg'), 3)}° ({h2})", "°"],
        ["精度等级 (GB/T 10095)", f"{i1.get('accuracy_grade', 7)} 级", f"{i3.get('accuracy_grade', 7)} 级", "-"],
        ["中心距 a", fmt(s1.get("a_mm"), 2), fmt(s2.get("a_mm"), 2), "mm"],
        ["分度圆 d1 / d2", f"{fmt(s1.get('d1_mm'), 2)} / {fmt(s1.get('d2_mm'), 2)}", f"{fmt(s2.get('d1_mm'), 2)} / {fmt(s2.get('d2_mm'), 2)}", "mm"],
        ["齿顶圆 da1 / da2", f"{fmt(s1.get('da1_mm'), 2)} / {fmt(s1.get('da2_mm'), 2)}", f"{fmt(s2.get('da1_mm'), 2)} / {fmt(s2.get('da2_mm'), 2)}", "mm"],
        ["齿宽 b1 / b2", f"{fmt(s1.get('b1_mm'), 1)} / {fmt(s1.get('b2_mm'), 1)}", f"{fmt(s2.get('b1_mm'), 1)} / {fmt(s2.get('b2_mm'), 1)}", "mm"],
        ["跨测齿数 k1 / k2", f"{i1.get('k_span', '-')} / {i2.get('k_span', '-')}", f"{i3.get('k_span', '-')} / {i4.get('k_span', '-')}", "-"],
        ["公法线长度 Wk1 / Wk2", f"{fmt(i1.get('W_k_mm'), 3)} / {fmt(i2.get('W_k_mm'), 3)}", f"{fmt(i3.get('W_k_mm'), 3)} / {fmt(i4.get('W_k_mm'), 3)}", "mm"],
        ["固定弦齿厚 sc / 齿高 hc", f"{fmt(i1.get('s_c_mm'), 3)} / {fmt(i1.get('h_c_mm'), 3)}", f"{fmt(i3.get('s_c_mm'), 3)} / {fmt(i3.get('h_c_mm'), 3)}", "mm"],
        ["偏差 fpt/Fp/Fα/Fβ (小轮)", f"{i1.get('f_pt_um', '-')}/{i1.get('F_p_um', '-')}/{i1.get('F_alpha_um', '-')}/{i1.get('F_beta_um', '-')}", f"{i3.get('f_pt_um', '-')}/{i3.get('F_p_um', '-')}/{i3.get('F_alpha_um', '-')}/{i3.get('F_beta_um', '-')}", "μm"],
        ["接触应力 σ_H", fmt(s1.get("sigma_H"), 2), fmt(s2.get("sigma_H"), 2), "MPa"],
        ["弯曲应力 σ_F1 / σ_F2", f"{fmt(s1.get('sigma_F1'), 2)} / {fmt(s1.get('sigma_F2'), 2)}", f"{fmt(s2.get('sigma_F1'), 2)} / {fmt(s2.get('sigma_F2'), 2)}", "MPa"],
        ["圆周力 Ft / 径向力 Fr / 轴向力 Fa", f"{fmt(s1.get('Ft_N'), 1)} / {fmt(s1.get('Fr_N'), 1)} / {fmt(s1.get('Fa_N'), 1)}", f"{fmt(s2.get('Ft_N'), 1)} / {fmt(s2.get('Fr_N'), 1)} / {fmt(s2.get('Fa_N'), 1)}", "N"],
    ]


def build_shaft_strength_rows(ctx: dict[str, Any]) -> list[list[str]]:
    m13 = ctx["summaries"]["M13"]
    rows = [["轴号", "控制危险截面", "截面直径 d (mm)", "当量应力 σ_ca (MPa)", "S_σ / S_τ", "综合安全系数 S_total", "校核结果"]]
    for s_key, label in (("shaft_I", "I 轴"), ("shaft_II", "II 轴"), ("shaft_III", "III 轴")):
        s = m13.get(s_key, {})
        rows.append([
            label,
            str(s.get("governing_section", "-")),
            fmt(s.get("d_crit_mm"), 1),
            fmt(s.get("sigma_ca_MPa"), 2),
            f"{fmt(s.get('S_sigma'), 2)} / {fmt(s.get('S_tau'), 2)}",
            fmt(s.get("S_total"), 2),
            fmt(s.get("passed")),
        ])
    return rows


def build_dangerous_sections_rows(ctx: dict[str, Any]) -> list[list[str]]:
    m13 = ctx["summaries"]["M13"]
    rows = [["轴号", "危险截面", "集中类型", "d (mm)", "σ_ca (MPa)", "S_total", "校核"]]
    for s_key, label in (("shaft_I", "I轴"), ("shaft_II", "II轴"), ("shaft_III", "III轴")):
        for sec in m13.get(s_key, {}).get("dangerous_sections", []):
            rows.append([
                label,
                str(sec.get("section_id", "-")),
                str(sec.get("section_type", "-")),
                fmt(sec.get("d_mm"), 1),
                fmt(sec.get("sigma_ca_MPa"), 2),
                fmt(sec.get("S_total"), 2),
                fmt(sec.get("passed")),
            ])
    return rows


def build_bearing_rows(ctx: dict[str, Any]) -> list[list[str]]:
    m14 = ctx["summaries"]["M14"]
    sel = m14.get("selected", {})
    life = m14.get("life_eval", {})
    rows = [["轴号", "轴承型号", "配置/垫片", "内部/轴向力 Fa1/Fa2 (N)", "最小寿命 L10h (h)", "静安全 S0", "校核结果"]]
    for s_key, label in (("shaft_I", "I 轴"), ("shaft_II", "II 轴"), ("shaft_III", "III 轴")):
        b = sel.get(s_key, {})
        le = life.get(s_key, {})
        ax = le.get("axial_setting", {})
        arr_cn = "正装(X)" if ax.get("arrangement") == "face_to_face_X" else "两端固定"
        rows.append([
            label,
            f"{b.get('designation', '-')} (d={b.get('d_mm', '-')})",
            f"{arr_cn} / {ax.get('shim_pack_mm', 0.5)}mm",
            f"{fmt(le.get('Fa1_N'), 0)} / {fmt(le.get('Fa2_N'), 0)}",
            fmt(le.get("L10h_min_h"), 1),
            fmt(le.get("S0_min", "-"), 2),
            fmt(le.get("passed")),
        ])
    return rows


def build_tolerance_fits_rows(ctx: dict[str, Any]) -> list[list[str]]:
    tol = ctx.get("tolerance_report", {})
    items = tol.get("fits", {}).get("items", [])
    if not items:
        return []
    rows = [["配合部位", "配合代号", "最小间隙/过盈 (μm)", "最大间隙/过盈 (μm)", "校核"]]
    for it in items:
        rows.append([
            str(it.get("location", "")),
            str(it.get("fit", "")),
            str(it.get("min_clearance_um", "")),
            str(it.get("max_clearance_um", "")),
            fmt(it.get("passed")),
        ])
    return rows


def build_axial_chain_rows(ctx: dict[str, Any]) -> list[list[str]]:
    tol = ctx.get("tolerance_report", {})
    shafts = tol.get("tolerance_stackup", {}).get("shafts", [])
    if not shafts:
        return []
    rows = [["轴号", "极限半公差 (mm)", "RSS半公差 (mm)", "热膨胀 (mm)", "垫片组 (mm)", "最坏壁隙 (mm)", "校核"]]
    for sh in shafts:
        rows.append([
            str(sh.get("shaft", "")),
            fmt(sh.get("worst_case_half_mm"), 3),
            fmt(sh.get("rss_half_mm"), 3),
            fmt(sh.get("thermal_expansion_mm"), 3),
            fmt(sh.get("shim_pack_mm"), 2),
            fmt(sh.get("worst_case_wall_clearance_mm"), 2),
            fmt(sh.get("passed")),
        ])
    return rows


def build_traceability_rows(ctx: dict[str, Any]) -> list[list[str]]:
    tr = ctx.get("traceability_report", {})
    entries = tr.get("entries", [])
    if not entries:
        return []
    rows = [["参数类别", "关键项目", "数值/规格", "标准/教材来源"]]
    for e in entries:
        rows.append([
            str(e.get("category", "")),
            str(e.get("key", "")),
            str(e.get("value", "")),
            str(e.get("standard_or_source", "")),
        ])
    return rows


def build_bom_rows(ctx: dict[str, Any]) -> list[list[str]]:
    items = ctx.get("bom_items", [])
    if not items:
        return []
    rows = [["序号", "零件/标准件代号", "数量", "关键规格摘要"]]
    for idx, it in enumerate(items, 1):
        spec = it.get("spec", {})
        if isinstance(spec, dict):
            summary = spec.get("designation") or spec.get("model") or spec.get("material") or f"qty={it.get('qty', 1)}"
        else:
            summary = str(spec)
        rows.append([str(idx), str(it.get("item", "")), str(it.get("qty", 1)), str(summary)])
    return rows


def build_keys_couplings_rows(ctx: dict[str, Any]) -> list[list[str]]:
    m16 = ctx["summaries"]["M16"].get("keys", {})
    rows = [["安装位置", "平键规格", "轴径 d (mm)", "有效长度 l (mm)", "挤压应力 σ_p (MPa)", "校核结果"]]
    for k_name, kd in m16.items():
        rows.append([
            k_name,
            str(kd.get("designation", "-")),
            fmt(kd.get("d_mm"), 1),
            fmt(kd.get("l_eff_mm"), 1),
            fmt(kd.get("sigma_p_MPa"), 2),
            fmt(kd.get("passed")),
        ])
    return rows


def build_housing_lubrication_rows(ctx: dict[str, Any]) -> list[list[str]]:
    m18 = ctx["summaries"]["M18"]
    m19 = ctx["summaries"]["M19"]
    oil = m19.get("oil", {})
    return [
        ["项目", "参数 / 规格", "单位 / 说明"],
        ["箱体材料", str(m18.get("material", "HT200")), "-"],
        ["箱壁厚度 δ / δ1", f"{fmt(m18.get('delta_mm'), 1)} / {fmt(m18.get('delta1_mm'), 1)}", "mm"],
        ["箱体外形 L × W × H", f"{fmt(m18.get('envelope_L_mm'), 1)} × {fmt(m18.get('envelope_W_mm'), 1)} × {fmt(m18.get('envelope_H_mm'), 1)}", "mm"],
        ["轴中心高", fmt(m18.get("shaft_center_height_mm"), 1), "mm"],
        ["地脚螺栓 / 轴承盖螺栓 / 箱盖螺栓", f"{m18.get('foundation_bolt', '-')} / {m18.get('bearing_cap_bolt', '-')} / {m18.get('housing_flange_bolt', '-')}", "-"],
        ["齿轮润滑方式", str(m19.get("gear_lubrication_method", "splash_oil_bath")), str(oil.get("grade", "-"))],
        ["推荐油量 / 浸油深度", f"{fmt(m19.get('recommended_oil_volume_L'), 2)} L / {fmt(m19.get('immersion_depth_mm'), 1)} mm", "-"],
        ["轴承润滑 / 轴封", f"{m19.get('bearing_lubrication', '-')} / {m19.get('shaft_seal_type', '-')}", "-"],
    ]


def build_verification_rows(ctx: dict[str, Any]) -> list[list[str]]:
    ver = ctx.get("verification", {})
    checks = ver.get("checks", [])
    rows = [["校验项", "计算值", "独立验算值", "相对误差", "结果"]]
    for c in checks[:20]:
        rows.append([
            str(c.get("check", "")),
            fmt(c.get("actual"), 4),
            fmt(c.get("expected"), 4),
            fmt(c.get("rel_error"), 6),
            fmt(c.get("passed", False)),
        ])
    return rows
