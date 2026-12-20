"""Stage 15.3/15.4: General parameterized composers for all reducer part drawings (shafts, gears, endcaps, housings)."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ezdxf.enums import TextEntityAlignment as Align

from gb_layout_engine import (
    AXIS,
    BBoxManager,
    DIM,
    NOTE,
    THICK,
    THIN,
    add_aligned_datum,
    add_general_roughness_corner,
    fmt_center_dist,
    fmt_clean,
    fmt_keyway_depth,
    format_bearing_fit,
)


def _hand_label_cn(hand: str) -> str:
    return {"RH": "右旋", "LH": "左旋"}.get(str(hand), "直齿")


def _mat_label(eng: dict | None, key: str, default_mat: str, default_ht: str, default_hbw: int) -> tuple[str, str, int]:
    if not eng:
        return default_mat, default_ht, default_hbw
    mods = eng.get("modules", {})
    if key == "shaft":
        sm = mods.get("M11_shaft_design", {}).get("summary", {}).get("shaft_material", {})
    else:
        sm = mods.get("M07_gear_material", {}).get("summary", {}).get(key, {})
    return (
        str(sm.get("material", default_mat)),
        str(sm.get("heat_treatment", default_ht)),
        int(sm.get("hbw", default_hbw)),
    )


def _shaft_keyways(cad: dict, shaft_key: str) -> list[dict[str, Any]]:
    conn_map = {
        "shaft_I": ("input_coupling",),
        "shaft_II": ("gear_2_hub", "gear_3_hub"),
        "shaft_III": ("gear_4_hub", "output_coupling"),
    }
    targets = conn_map[shaft_key]
    out: list[dict[str, Any]] = []
    for kname, kw in cad.get("hardware", {}).items():
        if kw.get("kind") == "key" and kw.get("connection") in targets and kname.endswith("_1"):
            out.append(kw)
    out.sort(key=lambda k: float(k.get("z", 0.0)))
    return out


def _pick_reference_seg_idx(segs: list[dict[str, Any]]) -> int:
    """Pick the least critical non-locating/spacer segment to mark as (ref) so chain is never closed."""
    for idx, seg in enumerate(segs):
        if seg.get("feature") in ("locating_shoulder", "sleeve_seat", "spacer"):
            if idx not in (0, len(segs) - 1):
                return idx
    return max(0, len(segs) - 2)


def compose_shaft(
    s,
    cad: dict,
    shaft_key: str,
    path: Path,
    eng: dict | None = None,
    prefix: str = "TC-B43",
) -> dict[str, Any]:
    """Compose GB-compliant part drawing for shaft_I (integral pinion), shaft_II, or shaft_III."""
    sh = cad["shafts"][shaft_key]
    segs = sh["segments"]
    length = float(sh["total_length_mm"])
    sc_v = s.scale
    brgs = cad["bearings"][shaft_key]
    brg_des = brgs[0]["designation"]
    d_brg = float(brgs[0]["d"])
    pinion = cad["gears"]["gear_1"] if shaft_key == "shaft_I" else None

    x = 56.0
    y = 148.0
    end = x + length * sc_v
    bb = BBoxManager(pad=1.2)
    seg0_x = float(segs[0]["x_start_mm"])

    if shaft_key in ("shaft_II", "shaft_III") and "main" in s.views:
        # Exclude ACI 5 datum/constraint splines extending to assembly origin
        s.views["main"]["excluded_colors"] = sorted(set(s.views["main"].get("excluded_colors", [])) | {5})
    s.nx("main", (x + length * sc_v / 2.0, y), -90)
    if "side" in s.views and pinion is not None:
        sx_c = max(372.0, end + 42.0)
        s.nx("side", (sx_c, y))
        s.cross(sx_c, y, pinion["da"] * sc_v / 2.0 + 4.5)
        s.dim(
            (sx_c, y - pinion["da"] * sc_v / 2.0),
            (sx_c, y + pinion["da"] * sc_v / 2.0),
            sx_c + pinion["da"] * sc_v / 2.0 + 10.0,
            f"φ{fmt_clean(pinion['da'], 2)}",
            True,
        )
        bb.add_rect(sx_c - 30.0, y - 35.0, sx_c + 30.0, y + 35.0, "side_view")

    s.line((x - 5.0, y), (end + 5.0, y), AXIS)

    ref_idx = _pick_reference_seg_idx(segs)
    max_r = max((pinion["da"] if seg["feature"] == "integral_pinion" and pinion else seg["diameter_mm"]) for seg in segs) * sc_v / 2.0
    bb.add_rect(x - 4.0, y - max_r - 4.0, end + 4.0, y + max_r + 4.0, "shaft_body")

    # Axial chain & dynamic diameter labels
    dim_y_chain = 92.0
    bearing_dim_xs: list[float] = []
    for i, seg in enumerate(segs):
        a = x + (float(seg["x_start_mm"]) - seg0_x) * sc_v
        b = a + float(seg["length_mm"]) * sc_v
        feat = seg.get("feature", "")
        dia = float(pinion["da"] if feat == "integral_pinion" and pinion else seg["diameter_mm"])
        r = dia * sc_v / 2.0
        if feat != "turning_relief":
            s.dim((a, y - r), (b, y - r), dim_y_chain, "(<>)" if i == ref_idx else "<>")
        if feat in ("turning_relief",):
            continue

        # Fit notation per GB/T 1800.2-2020
        fit = ""
        if feat == "bearing_journal":
            fit = f" {format_bearing_fit(dia, 'shaft').split()[-1]}"
        elif feat in ("input_coupling_keyway", "output_coupling_keyway", "high_speed_wheel", "low_speed_pinion", "low_speed_wheel"):
            fit = " k6"

        pref_x = (a + b) / 2.0
        if i == 0:
            pref_x = max(x - 10.0, a + 6.0)
        elif i == len(segs) - 1:
            pref_x = min(end + 10.0, b - 6.0)

        px, _ = bb.place_box(
            pref_x, y, 12.0, 2 * r + 8.0,
            dirs=((1.0, 0.0), (-1.0, 0.0)), step=7.5, max_steps=6, tag=f"dia_{i}",
        )
        px = min(max(a + 2.0, px), b - 2.0) if (b - a) >= 10.0 else pref_x
        s.dim((px, y - r), (px, y + r), px, f"φ{fmt_clean(dia, 1)}{fit}", True)
        if feat == "bearing_journal":
            bearing_dim_xs.append(px)

    s.dim((x, dim_y_chain), (end, dim_y_chain), 78.0)

    # Pitch circle lines for integral pinion
    if pinion is not None:
        px0 = x + (pinion["x_center_mm"] - pinion["b"] / 2.0) * sc_v
        px1 = x + (pinion["x_center_mm"] + pinion["b"] / 2.0) * sc_v
        s.line((px0, y + pinion["d"] * sc_v / 2.0), (px1, y + pinion["d"] * sc_v / 2.0), AXIS)
        s.line((px0, y - pinion["d"] * sc_v / 2.0), (px1, y - pinion["d"] * sc_v / 2.0), AXIS)
        s.leader((px1, y + segs[min(5, len(segs) - 1)]["diameter_mm"] * sc_v / 2.0 + 0.5), (px1 + 12.0 * sc_v, 180.0), "R1.5")

    # Aligned Datums A & B on bearing diameter dimension lines (GB/T 1182-2018)
    max_r = max(float(sg["diameter_mm"]) for sg in segs) * sc_v / 2.0
    y_datum = min(188.0, y + max_r + 12.0)
    for b_idx, brg in enumerate(brgs[:2]):
        bx = bearing_dim_xs[b_idx] if b_idx < len(bearing_dim_xs) else (x + float(brg["x_pos"]) * sc_v)
        lbl = "A" if b_idx == 0 else "B"
        add_aligned_datum(s, bx, y_datum, lbl)

    # Roughness & GDT frames (clear of Datum A/B, removed sections, and gear parameter table)
    s.rough(x + 18.0 * sc_v, y + float(segs[0]["diameter_mm"]) * sc_v / 2.0, "1.6")
    s.rough(end - 12.0 * sc_v, y + d_brg * sc_v / 2.0, "1.6")
    if pinion is not None:
        gdt_x, gdt_y1, gdt_y2 = 168.0, 222.0, 208.0
    else:
        gdt_x, gdt_y1, gdt_y2 = 325.0, 214.0, 198.0
    s.frame(gdt_x, gdt_y1, (end - 4.0 * sc_v, y + d_brg * sc_v / 2.0), "0.015")
    s.frame(gdt_x, gdt_y2, (end - 14.0 * sc_v, y + d_brg * sc_v / 2.0), "0.015", runout=True)
    s.leader((end, y - d_brg * sc_v / 2.0), (end + 18.0, y - 22.0), "C1.5")
    s.leader((x, y + float(segs[0]["diameter_mm"]) * sc_v / 2.0 * 0.4), (max(32.0, x - 14.0), y + 28.0), "2×B3.15/10", left=False)

    # Keyways & enlarged removed sections (1 section per keyway)
    keyways = _shaft_keyways(cad, shaft_key)
    sec_labels = ["A-A", "B-B", "C-C"]
    sec_x_positions = [85.0, 165.0, 245.0]
    for k_idx, key in enumerate(keyways):
        k0 = x + (float(key["z"]) - seg0_x) * sc_v
        kl = float(key["length"]) * sc_v
        kd = float(key["diameter"])
        kr_bot = (kd / 2.0) * sc_v
        kr_top = (kd / 2.0 - float(key["depth"])) * sc_v
        s.line((k0, y - kr_bot), (k0 + kl, y - kr_bot), "细虚线")
        s.line((k0, y - kr_top), (k0 + kl, y - kr_top), "细虚线")
        for k_edge in (k0, k0 + kl):
            s.line((k_edge, y - kr_top), (k_edge, y - kr_bot - 0.5), "细虚线")
        dim_kw_y = 107.0 + k_idx * 8.0
        s.dim((k0, y - kr_bot - 0.5), (k0 + kl, y - kr_bot - 0.5), dim_kw_y)

        # Removed section
        cx = sec_x_positions[k_idx] if len(keyways) > 1 else max(85.0, k0 + kl / 2.0)
        cy = 235.0
        sc = 2.0 if kd <= 26 else (1.5 if kd <= 42 else 1.0)
        r = kd * sc / 2.0
        half = float(key["width"]) * sc / 2.0
        lip = math.sqrt(max(1e-3, r * r - half * half))
        floor = r - float(key["depth"]) * sc
        arc = math.tan((2 * math.pi - 2 * math.asin(min(0.99, half / r))) / 4.0)
        outline = [(cx + half, cy - lip, arc), (cx - half, cy - lip, 0),
                   (cx - half, cy - floor, 0), (cx + half, cy - floor, 0)]
        s.m.add_lwpolyline(outline, format="xyb", close=True, dxfattribs={"layer": THICK})
        s.hatch(outline)
        sec_tag = sec_labels[k_idx]
        s.box(sec_tag, cx - r, cy - r, 2 * r, 2 * r)
        s.cross(cx, cy, r + 4.0)
        s.text(cx, cy + r + 10.0, f"{sec_tag}  ({sc:g}:1)", 4.0)
        s.dim((cx - half, cy - lip), (cx + half, cy - lip), cy - r - 11.0, f"{key['width']:g} N9", scale=sc)
        d_t1_txt = fmt_keyway_depth(kd - float(key["depth"]), int(round(key["width"])), is_hub=False)
        s.dim((cx + half, cy - floor), (cx, cy + r), cx + r + 12.0, d_t1_txt, True, sc)

    if pinion is not None:
        insp = pinion.get("inspection", {})
        hand_cn = _hand_label_cn(pinion.get("helix_hand", "none"))
        grade = insp.get("accuracy_grade", pinion.get("accuracy_grade", 7))
        p_rows = [
            ("法向模数 mn / mm", f"{pinion['mn']:g}"),
            ("齿数 z / 旋向", f"{pinion['z']} / {hand_cn}"),
            ("压力角 α / 螺旋角 β", f"20° / {abs(pinion['beta_deg']):g}°"),
            ("中心距 a1 / mm", fmt_center_dist(float(cad["a1"]))),
            ("分度圆 d / 齿根圆 df", f"{fmt_clean(pinion['d'], 2)} / {fmt_clean(pinion['df'], 2)}"),
            ("精度等级 GB/T 10095", f"{grade} 级"),
            ("跨测齿数 k / 公法线 Wk", f"{insp.get('k_span', '-')} / {insp.get('W_k_mm', '-')} mm"),
            ("fpt / Fp / Fα / Fβ (μm)", f"{insp.get('f_pt_um', '-')} / {insp.get('F_p_um', '-')} / {insp.get('F_alpha_um', '-')} / {insp.get('F_beta_um', '-')}"),
        ]
        s.table(266.0, 270.0, 134.0, "齿轮轴参数表", p_rows, 7.0)
        s.details.update(axial_chain_mm=[a["length_mm"] for a in segs])

    add_general_roughness_corner(s, 420.0, 297.0, "12.5")
    s_mat, s_ht, s_hbw = _mat_label(eng, "shaft", "40Cr", "调质", 265)
    title_map = {"shaft_I": "高速齿轮轴（输入轴）", "shaft_II": "中间轴", "shaft_III": "输出轴"}
    code_map = {"shaft_I": f"{prefix}-01-01", "shaft_II": f"{prefix}-02-S2", "shaft_III": f"{prefix}-02-05"}
    notes = [
        f"{s_ht}处理，硬度 {s_hbw} HBW。表面不得有裂纹、磕碰及毛刺。",
        "未注尺寸公差按 GB/T 1804-m，未注几何公差按 GB/T 1184-K。",
        "键槽两侧面粗糙度 Ra 3.2，轴端倒角 C1.5，中心孔按 GB/T 145-2001。",
        f"两轴承挡配 {brg_des} 轴承，以公共轴线 A-B 为基准控制跳动。",
    ]
    return s.finish(path, title_map[shaft_key], code_map[shaft_key], f"{s_mat} {s_ht}", notes)


def compose_gear(
    s,
    cad: dict,
    gear_key: str,
    path: Path,
    eng: dict | None = None,
    prefix: str = "TC-B43",
    section_fn=None,
) -> dict[str, Any]:
    """Compose GB-compliant part drawing for gear_4 (or gear_2/gear_3) with aligned datum & full tolerances."""
    g = cad["gears"][gear_key]
    web = g.get("web_spec")
    sc = s.scale
    x, y, ax = 174.0, 220.0, 358.0
    r, bore = float(g["da"]) * sc / 2.0, float(g["bore_d"]) * sc / 2.0
    ents = s.nx("main", (x, y), gear=g)
    s.cross(x, y, r + 5.0)
    s.m.add_circle((x, y), float(g["d"]) * sc / 2.0, dxfattribs={"layer": AXIS})

    # Outside diameter dim & bore dim pulled cleanly outside bore circle
    s.dim((x, y - r), (x, y + r), x - r - 18.0, f"φ{fmt_clean(g['da'], 2)}", True)
    bore_dim_y = y - r - 12.0
    s.dim((x - bore, y), (x + bore, y), bore_dim_y, f"φ{fmt_clean(g['bore_d'], 1)} H7")
    add_aligned_datum(s, x + bore + 18.0, bore_dim_y, "A")

    bw = float(g["slots"][0]["width"])
    bw_s = bw * sc
    s.dim((x - bw_s / 2.0, y + bore + 3.2 * sc), (x + bw_s / 2.0, y + bore + 3.2 * sc), y + r + 14.0, f"{bw:g} JS9")
    s.leader((x + 0.6 * float(g["d"]) * sc / 2.0, y + 0.8 * float(g["d"]) * sc / 2.0), (x + 81.0, y + r + 14.0), f"φ{fmt_clean(g['d'], 2)}")
    s.cut((x, y), (0, 1), r)

    pcd = None
    has_holes = bool(web and web.get("hole_count", 0) > 0)
    if has_holes:
        holes = [e.dxf.center for e in ents if e.dxftype() == "CIRCLE"
                 and abs(e.dxf.radius - web["hole_diameter"] / 2.0) < 0.05]
        origin = next(e.dxf.center for e in ents if e.dxftype() == "CIRCLE"
                      and abs(e.dxf.radius - web["hub_od"] / 2.0) < 0.05)
        pcd = round(2.0 * holes[0].distance(origin), 2)
        s.m.add_circle((x, y), pcd * sc / 2.0, dxfattribs={"layer": AXIS})
        for p in holes:
            s.cross(x + (p.x - origin.x) * sc, y + (p.y - origin.y) * sc, web["hole_diameter"] * sc / 2.0 + 3.0)
        diag = pcd * sc / math.sqrt(8)
        s.leader((x - diag - 8.485 * sc, y + diag + 8.485 * sc), (x - 84.0, y + r + 15.0),
                 f"{len(holes)}-φ{web['hole_diameter']:g}", True)
        s.leader((x - 0.4 * pcd * sc / 2.0, y - math.sqrt(0.84) * pcd * sc / 2.0), (x - 73.0, y - r - 12.0), f"φ{fmt_clean(pcd, 2)}", True)
        s.line((x, y), (x + 5, y - 5), THICK)
        s.line((x, y), (x, y + 7), THICK)
        s.line((x + 5, y - 5), (x + 0.7071 * r, y - 0.7071 * r), AXIS)
        s.cut((x, y), (1, -1), r, True)
    else:
        s.cut((x, y), (0, -1), r, True)

    if section_fn is not None:
        section_fn(s, ax, y, g, pcd)

    s.frame(ax - 74.0, y + r + 23.0, (ax + 13.0, y + r), "0.02", right=True)
    s.frame(ax + 32.0, y - r - 15.0, (ax + 10.0, y - r), "0.02", runout=True)

    insp = g.get("inspection", {})
    hand_cn = _hand_label_cn(g.get("helix_hand", "none"))
    grade = insp.get("accuracy_grade", g.get("accuracy_grade", 7))
    mate_map = {"gear_4": ("gear_3", "a2"), "gear_2": ("gear_1", "a1"), "gear_3": ("gear_4", "a2")}
    mate_k, cd_k = mate_map.get(gear_key, ("gear_3", "a2"))
    s.table(454.0, 388.0, 122.0, "齿轮参数表", [
        ("法向模数 mn / mm", f"{g['mn']:g}"),
        ("齿数 z / 旋向", f"{g['z']} / {hand_cn}"),
        ("压力角 α / 螺旋角 β", f"20° / {abs(g['beta_deg']):g}°"),
        ("分度圆 d / mm", fmt_clean(g["d"], 2)),
        ("齿顶圆 da / 齿根圆 df", f"{fmt_clean(g['da'], 2)} / {fmt_clean(g['df'], 2)}"),
        ("齿宽 b / 配对齿数", f"{g['b']:g} / {cad['gears'][mate_k]['z']}"),
        ("中心距 a / mm", fmt_center_dist(float(cad[cd_k]))),
        ("精度等级 GB/T 10095", f"{grade} 级"),
        ("跨测齿数 k / Wk", f"{insp.get('k_span', '-')} / {insp.get('W_k_mm', '-')} mm"),
        ("固定弦 sc / hc (mm)", f"{insp.get('s_c_mm', '-')} / {insp.get('h_c_mm', '-')}"),
        ("fpt / Fp / Fα / Fβ (μm)", f"{insp.get('f_pt_um', '-')} / {insp.get('F_p_um', '-')} / {insp.get('F_alpha_um', '-')} / {insp.get('F_beta_um', '-')}"),
    ], 7.4)

    add_general_roughness_corner(s, 594.0, 420.0, "12.5")
    mat_key = "pinion_material" if gear_key in ("gear_1", "gear_3") else "gear_material"
    g_mat, g_ht, g_hbw = _mat_label(eng, mat_key, "45钢", "正火", 195)
    notes = [
        f"{g_ht}处理，硬度 {g_hbw} HBW。去除毛刺，未注倒角 C1.5。",
        "以孔轴线 A 为检测基准，齿面不得有裂纹、磕碰及压痕。",
        "未注尺寸公差按 GB/T 1804-m，未注几何公差按 GB/T 1184-K。键槽侧面 Ra 3.2。",
    ]
    if has_holes:
        notes.append("四个减重孔沿圆周均布。A-A 为旋转剖，剖切面通过键槽及右下减重孔轴线。")
    if len(g.get("slots", [])) >= 2:
        notes.append("轮毂采用双键槽 180° 对称布置，加工时保证两键槽对称度。")
    title_map = {"gear_4": ("腹板大齿轮" if web else "低速大齿轮"), "gear_2": "高速级大齿轮", "gear_3": "低速级小齿轮"}
    code_map = {"gear_4": (f"{prefix}-01-04" if web else f"{prefix}-02-04"), "gear_2": f"{prefix}-02-06", "gear_3": f"{prefix}-02-07"}
    return s.finish(path, title_map[gear_key], code_map[gear_key], f"{g_mat} {g_ht}", notes)


def compose_endcap(
    s,
    cad: dict,
    kind: str,
    shaft_key: str,
    path: Path,
    eng: dict | None = None,
    prefix: str = "TC-B43",
) -> dict[str, Any]:
    """Compose GB-compliant endcap (through or blind) on A3_新.dwt with 2:1 seal groove detail."""
    is_through = (kind == "through")
    brg = cad["bearings"][shaft_key][0]
    d_spigot = float(brg["D"])
    d_shaft = float(brg["d"])
    d_bore = d_shaft + 1.0  # 0.5 mm radial clearance
    d_flange = d_spigot + 36.0
    d_pcd = d_spigot + 20.0
    n_bolts = 6 if d_spigot >= 85.0 else 4
    bolt_d = 9.0 if d_spigot >= 72.0 else 7.0
    cb_d = bolt_d + 6.0
    flange_t = 10.0
    spigot_l = 10.0
    total_l = 24.0 if is_through else 26.0
    sc = s.scale

    cx_end, cy = 290.0, 165.0
    x_sec = 155.0
    # 1. Right end view
    r_fl = d_flange * sc / 2.0
    r_sp = d_spigot * sc / 2.0
    r_pcd = d_pcd * sc / 2.0
    s.m.add_circle((cx_end, cy), r_fl, dxfattribs={"layer": THICK})
    s.m.add_circle((cx_end, cy), r_sp * 0.85, dxfattribs={"layer": THICK})
    if is_through:
        s.m.add_circle((cx_end, cy), (d_bore * sc / 2.0), dxfattribs={"layer": THICK})
    s.m.add_circle((cx_end, cy), r_pcd, dxfattribs={"layer": AXIS})
    s.cross(cx_end, cy, r_fl + 5.0)
    for idx in range(n_bolts):
        ang = math.radians(90.0 + idx * 360.0 / n_bolts)
        bx, by = cx_end + r_pcd * math.cos(ang), cy + r_pcd * math.sin(ang)
        s.m.add_circle((bx, by), bolt_d * sc / 2.0, dxfattribs={"layer": THICK})
        s.m.add_circle((bx, by), cb_d * sc / 2.0, dxfattribs={"layer": THICK})
        s.cross(bx, by, cb_d * sc / 2.0 + 2.0)
    s.box("side", cx_end - r_fl, cy - r_fl, 2 * r_fl, 2 * r_fl)

    # 2. Full-section main view (left of end view)
    x_left = x_sec - total_l * sc / 2.0
    x_face = x_left + (total_l - spigot_l) * sc
    x_fl_end = x_left + flange_t * sc
    x_right = x_left + total_l * sc
    r_inner = (d_bore / 2.0 if is_through else d_spigot * 0.36) * sc
    r_in_cav = (d_spigot * 0.40) * sc
    for sign in (1, -1):
        if is_through:
            pts = [
                (x_left, cy + sign * r_inner),
                (x_face, cy + sign * r_inner),
                (x_face, cy + sign * (r_in_cav)),
                (x_fl_end, cy + sign * r_in_cav),
                (x_fl_end, cy + sign * r_fl),
                (x_face, cy + sign * r_fl),
                (x_face, cy + sign * r_sp),
                (x_right, cy + sign * r_sp),
                (x_right, cy + sign * r_in_cav),
                (x_left + 8.0 * sc, cy + sign * r_in_cav),
                (x_left + 8.0 * sc, cy + sign * r_inner),
            ]
        else:
            pts = [
                (x_left, cy),
                (x_left, cy + sign * r_sp * 0.78),
                (x_fl_end, cy + sign * r_fl),
                (x_face, cy + sign * r_fl),
                (x_face, cy + sign * r_sp),
                (x_right, cy + sign * r_sp),
                (x_right, cy + sign * r_in_cav),
                (x_left + 6.0 * sc, cy + sign * r_in_cav),
                (x_left + 6.0 * sc, cy),
            ]
        s.m.add_lwpolyline(pts, close=True, dxfattribs={"layer": THICK})
        s.hatch(pts)
        # Bolt hole centerline in section
        by_hole = cy + sign * r_pcd
        s.line((x_fl_end - 2.0, by_hole), (x_face + 2.0, by_hole), AXIS)
        s.line((x_fl_end, by_hole - bolt_d * sc / 2.0), (x_face, by_hole - bolt_d * sc / 2.0), THICK)
        s.line((x_fl_end, by_hole + bolt_d * sc / 2.0), (x_face, by_hole + bolt_d * sc / 2.0), THICK)

    s.line((x_left - 6.0, cy), (x_right + 6.0, cy), AXIS)
    s.box("main", x_left, cy - r_fl, total_l * sc, 2 * r_fl)

    # Dimensions & tolerances
    s.dim((x_right, cy - r_sp), (x_right, cy + r_sp), x_right + 14.0, f"φ{fmt_clean(d_spigot, 1)} f7", True)
    s.dim((x_face, cy - r_fl), (x_face, cy + r_fl), x_left - 18.0, f"φ{fmt_clean(d_flange, 1)}", True)
    s.dim((x_face, cy - r_pcd), (x_face, cy + r_pcd), x_left - 32.0, f"φ{fmt_clean(d_pcd, 1)}", True)
    if is_through:
        s.dim((x_left, cy - r_inner), (x_left, cy + r_inner), x_left - 45.0, f"φ{fmt_clean(d_bore, 1)}", True)
    s.dim((x_left, cy - r_fl), (x_right, cy - r_fl), cy - r_fl - 14.0)
    s.dim((x_face, cy - r_fl), (x_right, cy - r_fl), cy - r_fl - 26.0)
    s.rough(x_right - 3.0, cy + r_sp, "3.2")
    s.rough(x_face, cy + r_fl * 0.75, "3.2")

    # Bolt hole leader
    ang45 = math.radians(45.0)
    s.leader(
        (cx_end + r_pcd * math.cos(ang45), cy + r_pcd * math.sin(ang45)),
        (cx_end + r_fl + 12.0, cy + r_fl + 10.0),
        f"{n_bolts}×φ{fmt_clean(bolt_d)} EQS",
    )

    # 2:1 Local enlargement for through-cap oil seal groove (per LJT04.33 p.93)
    if is_through:
        dx, dy = 52.0, 175.0
        g_pts = [(dx - 6.0, dy), (dx + 6.0, dy), (dx + 6.0, dy + 16.0), (dx + 3.0, dy + 16.0),
                 (dx + 4.5, dy + 6.0), (dx - 4.5, dy + 6.0), (dx - 3.0, dy + 16.0), (dx - 6.0, dy + 16.0)]
        s.m.add_lwpolyline(g_pts, close=True, dxfattribs={"layer": THICK})
        s.hatch(g_pts)
        s.dim((dx - 4.5, dy + 6.0), (dx + 4.5, dy + 6.0), dy - 10.0, "5.5", scale=2.0)
        s.dim((dx + 3.0, dy + 16.0), (dx + 4.5, dy + 6.0), dx + 14.0, "4", True, scale=2.0)
        s.text(dx, dy + 24.0, "2:1", 4.0)
        s.box("detail", dx - 6.0, dy, 12.0, 16.0)

    add_general_roughness_corner(s, 420.0, 297.0, "12.5")
    h_mat = str(cad.get("housing", {}).get("material", "HT200"))
    title = "透盖（轴承端盖）" if is_through else "闷盖（轴承端盖）"
    code = f"{prefix}-02-12A" if is_through else f"{prefix}-02-12B"
    notes = [
        f"{h_mat} 铸件不得有缩孔、裂纹及砂眼等缺陷。",
        "去毛刺飞边，未注铸造圆角 R2~R3，拔模斜度 1:10。",
        "未注尺寸公差按 GB/T 1804-c，未注几何公差按 GB/T 1184-L。",
    ]
    return s.finish(path, title, code, h_mat, notes)


def _compose_housing_common(
    s,
    cad: dict,
    is_cover: bool,
    path: Path,
    prefix: str,
) -> dict[str, Any]:
    h = cad["housing"]
    env = h["envelope"]
    sc = s.scale
    w_mm = float(env["L_mm"])
    d_mm = float(env["W_mm"])
    h_mm = float(h["cover_height"] if is_cover else h["base_height"])

    side_rot = -90 if ("side" in s.views and s.views["side"]["bbox"]["height"] > s.views["side"]["bbox"]["width"] + 5.0) else 0
    side_w = (
        (s.views["side"]["bbox"]["height"] if side_rot != 0 else s.views["side"]["bbox"]["width"]) * sc
        if "side" in s.views
        else d_mm * sc
    )
    top_h = s.views["top"]["bbox"]["height"] * sc if "top" in s.views else d_mm * sc
    side_x = min(565.0, 636.0 - side_w / 2.0)
    left = max(48.0, min(200.0, side_x - side_w / 2.0 - 24.0 - w_mm * sc))
    top_bottom = 98.0
    top_y = top_bottom + top_h
    base_y = min(505.0 - h_mm * sc, top_y + 38.0)

    # Place NX views
    s.nx("main", (left + w_mm * sc / 2.0, base_y + h_mm * sc / 2.0))
    if "side" in s.views:
        s.nx("side", (side_x, base_y + h_mm * sc / 2.0), angle=side_rot)
    if "top" in s.views:
        s.nx("top", (left + w_mm * sc / 2.0, top_y - top_h / 2.0))

    x0 = left - (float(h["x_min"]) - float(h["flange_width"])) * sc
    a1, a2 = float(cad["a1"]), float(cad["a2"])
    bores = h["bore_positions"]
    b_list = [
        (0.0, bores["shaft_I"]["D_mm"]),
        (a1, bores["shaft_II"]["D_mm"]),
        (a1 + a2, bores["shaft_III"]["D_mm"]),
    ]

    # Centerlines & center-distance tolerances
    axis_y = base_y if is_cover else (base_y + h_mm * sc)
    for bx_mm, bd in b_list:
        cx = x0 + bx_mm * sc
        s.cross(cx, axis_y, bd * sc / 2.0 + 4.0)
        s.line((cx, top_y + 4.0), (cx, top_bottom - 4.0), AXIS)

    s.dim((x0, axis_y), (x0 + a1 * sc, axis_y), base_y + h_mm * sc + 16.0, fmt_center_dist(a1, "a1"))
    s.dim((x0 + a1 * sc, axis_y), (x0 + (a1 + a2) * sc, axis_y), base_y + h_mm * sc + 16.0, fmt_center_dist(a2, "a2"))
    s.dim((left, base_y), (left + w_mm * sc, base_y), base_y - 16.0)
    s.dim((left, base_y), (left, base_y + h_mm * sc), left - 18.0, vertical=True)
    if "side" in s.views:
        sb = s.boxes["side"]
        s.dim((sb["xmin"], sb["ymin"]), (sb["xmax"], sb["ymin"]), sb["ymin"] - 16.0)

    # Bearing bore & datum annotations
    d1, d2, d3 = bores["shaft_I"]["D_mm"], bores["shaft_II"]["D_mm"], bores["shaft_III"]["D_mm"]
    bore_note = "（与箱座合箱配镗 H7）" if is_cover else " H7"
    s.leader((x0, axis_y + d1 * sc / 2.0), (x0 - 18.0, base_y + h_mm * sc + 36.0), f"φ{fmt_clean(d1, 1)}{bore_note}", left=True)
    s.leader((x0 + (a1 + a2) * sc, axis_y + d3 * sc / 2.0), (x0 + (a1 + a2) * sc + 18.0, base_y + h_mm * sc + 36.0), f"φ{fmt_clean(d3, 1)}{bore_note}")

    if not is_cover:
        # Three-datum system A (base), B (main bore), C (end face) per LJT06.02 p.156
        add_aligned_datum(s, left + w_mm * sc * 0.25, base_y - 8.0, "A")
        add_aligned_datum(s, x0 + (a1 + a2) * sc, base_y + h_mm * sc + 28.0, "B")
        s.frame(x0 + a1 * sc - 18.0, base_y + h_mm * sc + 50.0, (x0 + (a1 + a2) * sc, axis_y), "0.02")
        fx = sorted({round(p[0], 1) for p in h["feet"]})
        fz = sorted({round(p[1], 1) for p in h["feet"]})
        span_x = round(fx[-1] - fx[0], 1) if len(fx) >= 2 else w_mm
        span_z = round(fz[-1] - fz[0], 1) if len(fz) >= 2 else d_mm
        s.table(645.0, 520.0, 145.0, "箱座加工与安装要素", [
            ("轴承座孔 I / II / III", f"φ{fmt_clean(d1)} / φ{fmt_clean(d2)} / φ{fmt_clean(d3)} H7"),
            ("中心距 a1 / a2 (mm)", f"{fmt_center_dist(a1)} / {fmt_center_dist(a2)}"),
            ("中心高 H / mm", f"{fmt_clean(h_mm, 1)} ± 0.1"),
            ("地脚安装孔", f"4-φ{int(round(h['bolt_diameter']))} ({span_x:g}×{span_z:g})"),
            ("定位销孔 (配作)", f"2-φ{int(round(h.get('dowel_diameter', 8)))} H7"),
            ("孔平行度 / 同轴度", "0.02 A / φ0.02 B"),
        ], 9.0)
        s.rough(left + 12.0, base_y, "3.2")
        s.rough(x0 + a1 * sc, axis_y, "1.6")
        title, code = "下箱体（箱座）", f"{prefix}-02-01"
        notes = [
            f"{h.get('material', 'HT200')} 铸件须经人工时效处理，清除内腔残砂并涂耐油防锈漆。",
            "轴承座孔 φD1/φD2/φD3 H7 及定位销孔均须与箱盖合箱后一次镗削/铰削配作。",
            "以底面 A、主轴承孔 B、端面 C 为三基面检测；未注铸造圆角 R3~R5，斜度 1:10。",
            "未注尺寸公差按 GB/T 1804-m，未注几何公差按 GB/T 1184-K。",
        ]
    else:
        insp = h.get("inspection", {})
        s.table(645.0, 520.0, 145.0, "箱盖结构与配作要素", [
            ("半圆轴承孔 (合箱配镗)", f"φ{fmt_clean(d1)} / φ{fmt_clean(d2)} / φ{fmt_clean(d3)} H7"),
            ("中心距 a1 / a2 (mm)", f"{fmt_center_dist(a1)} / {fmt_center_dist(a2)}"),
            ("视孔窗口 / 螺钉孔", f"{insp.get('port_lx', 56):g}×{insp.get('port_lz', 44):g} / 4×M6"),
            ("定位销孔 (合箱配铰)", f"2-φ{int(round(h.get('dowel_diameter', 8)))} H7"),
            ("剖分面粗糙度", "Ra 3.2"),
        ], 9.0)
        s.rough(left + 12.0, base_y, "3.2")
        title, code = "上箱体（箱盖）", f"{prefix}-02-02"
        notes = [
            f"{h.get('material', 'HT200')} 铸件须经人工时效处理，清除内腔残砂并涂耐油防锈漆。",
            "半圆轴承孔及定位销孔须与箱座合箱配作，合箱剖分面刮研并涂密封胶。",
            "未注铸造圆角 R3~R5，铸造斜度 1:10，未注公差 GB/T 1804-m / GB/T 1184-K。",
        ]

    add_general_roughness_corner(s, 841.0, 594.0, "12.5")
    return s.finish(path, title, code, str(h.get("material", "HT200")), notes)


def compose_housing_base(s, cad: dict, path: Path, eng: dict | None = None, prefix: str = "TC-B43") -> dict[str, Any]:
    return _compose_housing_common(s, cad, False, path, prefix)


def compose_housing_cover(s, cad: dict, path: Path, eng: dict | None = None, prefix: str = "TC-B43") -> dict[str, Any]:
    return _compose_housing_common(s, cad, True, path, prefix)



def compose_support_cap(s, cad, seat, end, path, prefix):
    """Axial cut on the vertical diameter. Four off-plane holes shown in end view."""
    import shapely as sh
    design = cad["housing"]["support_design"]
    sc = s.scale
    cy, cx, xl = 165., 295., 130.
    xf = xl + seat["flange_t"]*sc
    xr = xf + end["reach"]*sc
    r = seat["boss_od"]*sc/2
    rs, ri, rb = [end[k]*sc/2 for k in ("register_d","relief","bore")]
    face = sh.Point(cx,cy).buffer(r, quad_segs=128).intersection(
        sh.box(cx+seat["left"]*sc,cy-r,cx+seat["right"]*sc,cy+r))
    s.m.add_lwpolyline(list(face.exterior.coords)[:-1],close=True,dxfattribs={"layer":THICK})
    for radius in (rs,ri):
        s.m.add_circle((cx,cy),radius,dxfattribs={"layer":"细虚线"})
    if rb:
        s.m.add_circle((cx,cy),rb,dxfattribs={"layer":THICK})
    s.m.add_circle((cx,cy),seat["pcd"]*sc/2,dxfattribs={"layer":AXIS})
    s.cross(cx,cy,r+4)
    hole=design["fastener"]["hole_d"]
    for dx,dy in seat["holes"]:
        x,y=cx+dx*sc,cy+dy*sc
        s.m.add_circle((x,y),hole*sc/2,dxfattribs={"layer":THICK})
        s.cross(x,y,hole*sc/2+1.8)
    # Dimension the actual pattern by rectangular coordinates, not equal spacing.
    dx,dy=map(abs,seat["holes"][0])
    s.dim((cx-dx*sc,cy+dy*sc),(cx+dx*sc,cy+dy*sc),cy+r+19)
    s.dim((cx+dx*sc,cy-dy*sc),(cx+dx*sc,cy+dy*sc),cx+r+15,vertical=True)
    s.leader((cx+dx*sc,cy-dy*sc-hole*sc/2),(cx+dx*sc+15,cy-r-15),
             f"4-φ{hole:g} 通孔")
    for offset in (seat["left"],seat["right"]):
        if abs(offset)*sc<r-.001:
            s.dim((cx,cy),(cx+offset*sc,cy),cy-r-25 if offset<0 else cy-r-35)
    s.box("side",cx-r,cy-r,2*r,2*r)
    s.cut((cx,cy),(0,1),r)
    s.cut((cx,cy),(0,-1),r,reverse=True)
    for sign in (1,-1):
        pts=[(xl,cy+sign*rb),(xf,cy+sign*rb),(xf,cy+sign*ri),
             (xr,cy+sign*ri),(xr,cy+sign*rs),(xf,cy+sign*rs),
             (xf,cy+sign*r),(xl,cy+sign*r)]
        if rb:
            s.m.add_lwpolyline(pts,close=True,dxfattribs={"layer":THICK})
        else:
            s.m.add_lwpolyline(pts[1:],dxfattribs={"layer":THICK})
        s.hatch(pts)
    if not rb:
        s.line((xl,cy-r),(xl,cy+r),THICK)
    s.line((xl-6,cy),(xr+6,cy),AXIS)
    s.box("main",xl,cy-r,xr-xl,2*r)
    s.text((xl+xr)/2,cy+r+34,"A-A",4)
    s.dim((xl,cy+r),(xf,cy+r),cy+r+10)
    s.dim((xl,cy+r),(xr,cy+rs),cy+r+21)
    for x,rad,at in [(xl,r,xl-16),(xr,rs,xr+28),(xr,ri,xr+14)]:
        s.dim((x,cy-rad),(x,cy+rad),at,"φ<>",vertical=True)
    if rb:
        s.dim((xl,cy-rb),(xl,cy+rb),xl-6,"φ<>",vertical=True)
        # Real 2:1 enlargement of the seal seat shoulder, without a fictitious groove.
        x,y=40.,160.
        pts=[(x,y),(x+2*seat["flange_t"],y),(x+2*seat["flange_t"],y+2*(ri-rb)/sc),
             (x+2*(seat["flange_t"]+end["reach"]),y+2*(ri-rb)/sc),
             (x+2*(seat["flange_t"]+end["reach"]),y+2*(rs-rb)/sc),
             (x+2*seat["flange_t"],y+2*(rs-rb)/sc),
             (x+2*seat["flange_t"],y+2*(r-rb)/sc),(x,y+2*(r-rb)/sc)]
        s.m.add_lwpolyline(pts,close=True,dxfattribs={"layer":THICK})
        s.hatch(pts)
        s.box("detail",x,y,pts[3][0]-x,pts[-1][1]-y)
        s.text(x+20,pts[-1][1]+8,"密封座 2:1",3.5)
    s.details.update(support_code=end["code"], cap_geometry=end, hole_offsets=seat["holes"],
                     review_required=design["review"])
    return s.finish(path, ("透盖" if rb else "闷盖")+end["code"][3:], prefix+"-"+end["code"],
                    cad["housing"]["material"],[
                    "孔组相对轴线对称，按配套轴承座孔位装配。",
                    "试设计，止口公差、密封及轴向调整待复核。"])
