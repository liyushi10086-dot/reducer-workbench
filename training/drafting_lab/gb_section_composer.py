"""TC-B43, paper dimensions in mm. NX outlines, analytical sections and GB annotations."""
import math

import ezdxf
from ezdxf import bbox
from ezdxf.enums import TextEntityAlignment as Align
from ezdxf.math import Matrix44, Vec2
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.npshapes import to_matplotlib_path
from matplotlib.patches import PathPatch
import numpy as np
import shapely

from gb_dwt_composer import (
    _apply_titleblock_and_bom, _dwt_to_dxf, _dxf_to_dwg, _sheet_dims,
    _scale_label, GEOM_TYPES, plt,
)
from gb_layout_engine import (
    NonCrossingBalloonPlacer,
    add_aligned_datum,
    add_general_roughness_corner,
    fmt_center_dist,
    fmt_clean,
    fmt_keyway_depth,
    format_bearing_fit,
    format_endcap_fit,
    format_gear_fit,
)
from reducer_part_composers import compose_gear, compose_shaft

THICK, THIN, AXIS, DIM, NOTE = "粗实线", "细实线", "细点画线", "尺寸", "文字及注释"
FONT = "长仿宋体"


def rectangle(x, y, w, h):
    return [(x, y), (x+w, y), (x+w, y+h), (x, y+h)]


def arrow(m, tip, tail, size=3):
    v = (Vec2(tail) - Vec2(tip)).normalize(size)
    p = Vec2(tip) + v
    m.add_solid([tip, p + v.orthogonal()*.16, p - v.orthogonal()*.16],
                dxfattribs={"layer": DIM})


def label(m, xy, text, height=3.5, align=Align.MIDDLE_CENTER):
    m.add_text(text, dxfattribs={"layer": NOTE, "style": FONT, "height": height,
                                 "width": .82}).set_placement(xy, align=align)


class PrintBackend(MatplotlibBackend):
    def draw_filled_paths(self, paths, properties):
        # TrueType contours already carry their winding. Reclassifying nested
        # strokes as holes can fill the interior of complex glyphs such as 图.
        patch = PathPatch(to_matplotlib_path(paths, detect_holes=False),
                          color=properties.color, linewidth=0, zorder=self._get_z())
        self.ax.add_patch(patch)


def preview(doc, path, size):
    # Preserve the sheet aspect ratio and physical line hierarchy at high resolution.
    w, h = size
    fig = plt.figure(figsize=(w/25.4, h/25.4), dpi=156 if w < 700 else 135)
    ax = fig.add_axes([0, 0, 1, 1])
    cfg = Configuration.defaults().with_changes(
        background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK,
        min_lineweight=.25, lineweight_scaling=2.15)
    Frontend(RenderContext(doc), PrintBackend(ax), config=cfg).draw_layout(doc.modelspace())
    fig.set_size_inches(w/25.4, h/25.4)
    ax.set_xlim(-2, w+2)
    ax.set_ylim(-2, h+2)
    ax.set_axis_off()
    fig.savefig(path, dpi=fig.dpi)
    plt.close(fig)


class Sheet:
    def __init__(self, template, work, views, scale=1.):
        self.template, self.work, self.views, self.scale = template, work, views, scale
        self.doc = ezdxf.readfile(_dwt_to_dxf(template, work, "gb"))
        self.m = self.doc.modelspace()
        self.boxes, self.imported, self.details = {}, 0, {}
        ds = self.doc.dimstyles.get("GB")
        ds.update_dxf_attribs(dict(dimlfac=1/scale, dimdsep=46, dimdec=2, dimzin=8,
                                   dimtxsty=FONT, dimtxt=3, dimasz=2.4, dimgap=.8, dimexo=.7))
        self.doc.header["$LTSCALE"] = .5

    def box(self, name, x, y, w, h):
        self.boxes[name] = dict(xmin=x, ymin=y, xmax=x+w, ymax=y+h, width=w, height=h)

    def nx(self, role, center, angle=0, gear=None, projected=None):
        raw = ezdxf.readfile(self.views[role]["raw_dxf"])
        # ACI 5 is assembly constraint graphics in this NX12 wrapper. Keep
        # original NURBS degree, knots and weights, including involute flanks.
        omit = self.views[role]["excluded_colors"]
        ents = [e for e in raw.layouts.get("S1") if e.dxftype() in GEOM_TYPES
                and e.dxf.color not in omit]
        bounds = bbox.extents(ents)
        origin = bounds.center
        if gear:
            origin = next(e.dxf.center for e in ents if e.dxftype() == "ARC"
                          and abs(e.dxf.radius - gear["bore_d"]/2) < .001)
        matrix = Matrix44.chain(Matrix44.translate(-origin.x, -origin.y, 0),
                                Matrix44.z_rotate(math.radians(angle)),
                                Matrix44.scale(self.scale), Matrix44.translate(*center, 0))
        placed = []
        for src in ents:
            e = src.copy()
            e.transform(matrix)
            e.update_dxf_attribs(dict(layer=THICK, color=256, linetype="BYLAYER", lineweight=-1))
            e.dxf.discard("true_color")
            self.m.add_entity(e)
            placed.append(e)
        b = bbox.extents(placed)
        self.box(role, b.extmin.x, b.extmin.y, b.size.x, b.size.y)
        self.imported += len(placed)
        if projected is not None:
            projected[role] = placed
        return ents

    def line(self, a, b, layer=THIN):
        self.m.add_line(a, b, dxfattribs={"layer": layer})

    def cross(self, x, y, r):
        self.line((x-r, y), (x+r, y), AXIS)
        self.line((x, y-r), (x, y+r), AXIS)

    def text(self, x, y, value, height=3.5, align=Align.MIDDLE_CENTER):
        label(self.m, (x, y), value, height, align)

    def dim(self, p, q, at, text="<>", vertical=False, scale=None):
        base = (at, p[1]) if vertical else (p[0], at)
        self.m.add_linear_dim(base=base, p1=p, p2=q, angle=90 if vertical else 0,
                              text=text, dimstyle="GB", dxfattribs={"layer": DIM},
                              override=dict(dimlfac=1/(scale or self.scale), dimdsep=46,
                                            dimdec=2, dimzin=8)).render()

    def leader(self, tip, bend, text, left=False, width=None):
        width = width or max(14, sum(3.9 if ord(c)>127 else 2.35 for c in text))
        end = (bend[0] + (-width if left else width), bend[1])
        self.line(tip, bend, DIM)
        arrow(self.m, tip, bend)
        self.line(bend, end, DIM)
        self.text((bend[0]+end[0])/2, bend[1]+3.1, text, 3.1)

    def table(self, x, top, w, title, rows, rh=9):
        bottom = top - rh*(1+len(rows))
        self.m.add_lwpolyline(rectangle(x, bottom, w, top-bottom), close=True,
                              dxfattribs={"layer": THICK})
        self.text(x+w/2, top-rh/2, title, 4.2)
        self.line((x+w*.5, top-rh), (x+w*.5, bottom))
        for i, (key, val) in enumerate(rows, 1):
            y = top-rh*i
            self.line((x, y), (x+w, y))
            self.text(x+4, y-rh/2, key, 3.1, Align.MIDDLE_LEFT)
            self.text(x+.75*w, y-rh/2, str(val), 3.25)

    def hatch(self, vertices, holes=(), pitch=2.6, angle=0):
        h = self.m.add_hatch(color=256, dxfattribs={"layer": "剖面符号", "lineweight": 13})
        # ISO ANSI31 already contains a 45 degree line. A further 45 turns it vertical.
        h.set_pattern_fill("ANSI31", color=256, angle=angle, scale=pitch/3.175)
        h.paths.add_polyline_path(vertices, is_closed=True, flags=1)
        for hole in holes:
            h.paths.add_polyline_path(hole, is_closed=True, flags=0)
        return h

    def datum(self, x, y):
        ins = self.m.add_blockref("基准", (x,y), dxfattribs={"layer": NOTE})
        ins.add_auto_attribs({"A":"A"})

    def rough(self, x, y, value):
        ins = self.m.add_blockref("粗糙度", (x,y), dxfattribs={"layer": NOTE})
        ins.add_auto_attribs({"CCD":value})

    def frame(self, x, y, tip, value, runout=False, right=False):
        kind = "RUNOUT" if runout else "COAX"
        name = "GB_GDT_" + kind
        b = self.doc.blocks.new(name)
        attr = {"layer": DIM, "lineweight": 25}
        b.add_lwpolyline(rectangle(0,-4,36,8), close=True, dxfattribs=attr)
        for k in (8,28):
            b.add_line((k,-4), (k,4), dxfattribs=attr)
        if runout:
            b.add_line((2,-2.2),(6,2.2), dxfattribs=attr)
            arrow(b,(6,2.2),(2,-2.2),2.6)
        else:
            for r in (1.15,2.35):
                b.add_circle((4,0), r, dxfattribs=attr)
        label(b,(18,0),("" if runout else "φ")+value,3.1)
        label(b,(32,0),"A",3.1)
        self.m.add_blockref(name, (x, y), dxfattribs={"layer": DIM})
        if tip[0] < x:
            bend = (tip[0], y)
            self.line((x, y), bend, DIM)
            self.line(bend, tip, DIM)
            arrow(self.m, tip, bend)
        elif tip[0] > x + 36.0:
            bend = (tip[0], y)
            self.line((x + 36.0, y), bend, DIM)
            self.line(bend, tip, DIM)
            arrow(self.m, tip, bend)
        else:
            attach_y = y - 4.0 if tip[1] < y else y + 4.0
            self.line((tip[0], attach_y), tip, DIM)
            arrow(self.m, tip, (tip[0], attach_y))

    def cut(self, center, direction, radius, reverse=False):
        u = Vec2(direction).normalize()
        v = u.orthogonal() * (-1 if reverse else 1)
        end = Vec2(center) + u*(radius+10)
        self.line(end-u*7, end+u*3, THICK)
        self.line(end+v*10, end, THICK)
        arrow(self.m, end, end+v*10, 4)
        self.text(*(end+v*8+u*5.5), "A", 4)

    def finish(self, path, title, number, material, notes, bom=None):
        attrs = {"设计":"AutoLab", "名称":title, "材料":material, "图号":number}
        if bom:
            centers = {"序号":5,"代号":31,"名称":73,"数量":102,"材料":130,"备注":165}
            for e in self.doc.blocks["明细表头"].query("TEXT"):
                caption = e.dxf.text.replace(" ","")
                e.update_dxf_attribs(dict(text=caption, style=FONT, width=.82, height=3.2))
                e.set_placement((centers[caption],4), align=Align.MIDDLE_CENTER)
        _apply_titleblock_and_bom(self.doc, self.m, attrs, self.scale, bom)
        self.text(38, 62, "技术要求", 4.6, Align.MIDDLE_LEFT)
        for i, line in enumerate(notes, 1):
            self.text(38, 62-8*i, f"{i}.  {line}", 3.4, Align.MIDDLE_LEFT)
        size = _sheet_dims(self.template)
        self.doc.header["$LIMMAX"] = size
        self.doc.set_modelspace_vport(height=size[1]*1.06, center=(size[0]/2,size[1]/2))
        dxf = self.work / "composed.dxf"
        self.doc.saveas(dxf)
        _dxf_to_dwg(dxf, path, self.work, "gb")
        return dict(out_dwg=str(path), out_png=str(path.with_suffix(".png")),
                    template=self.template, scale=self.scale, scale_label=_scale_label(self.scale),
                    sheet_mm=size, imported_entities=self.imported, bom_count=len(bom or []),
                    view_bboxes=self.boxes, details=self.details)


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


def shaft(s, cad, path, eng=None, prefix="TC-B43"):
    return compose_shaft(s, cad, "shaft_I", path, eng=eng, prefix=prefix)


def gear_section(s, x, y, g, pcd):
    """Upper radial half crosses the keyseat. Lower plane turns to the drilled web."""
    sc = s.scale
    w = g["b"] * sc
    tip, pitch, root, bore = (g[k] * sc / 2.0 for k in ("da", "d", "df", "bore_d"))
    key = g["slots"][0]
    t2_mm = key["height"] - key["depth"] + key["top_clearance"]
    t2 = t2_mm * sc
    web = g.get("web_spec")
    left, right = x - w / 2.0, x + w / 2.0
    s.box("side", left, y - tip, w, 2 * tip)
    s.line((left - 9, y), (right + 9, y), AXIS)
    for sign in (1, -1):
        bottom = bore + (t2 if sign == 1 else 0)
        if web:
            hub, rim = web["hub_od"] * sc / 2.0, web["rim_id"] * sc / 2.0
            tw = web["web_thickness"] * sc / 2.0
            profile = [(-w / 2, bottom), (w / 2, bottom), (w / 2, hub), (tw, hub), (tw, rim),
                       (w / 2, rim), (w / 2, root), (-w / 2, root), (-w / 2, rim), (-tw, rim),
                       (-tw, hub), (-w / 2, hub)]
            if sign == -1 and pcd is not None:
                pcd_s = pcd * sc
                hd_s = web["hole_diameter"] * sc
                lo, hi = (pcd_s - hd_s) / 2.0, (pcd_s + hd_s) / 2.0
                pieces = [profile[:4] + [(tw, lo), (-tw, lo)] + profile[10:],
                          [(tw, hi)] + profile[4:10] + [(-tw, hi)]]
                s.line((left - 3, y - pcd_s / 2.0), (right + 3, y - pcd_s / 2.0), AXIS)
            else:
                pieces = [profile]
        else:
            pieces = [rectangle(-w / 2, bottom, w, root - bottom)]
        for piece in pieces:
            points = [(x + u, y + sign * v) for u, v in piece]
            s.m.add_lwpolyline(points, close=True, dxfattribs={"layer": THICK})
            s.hatch(points)
        for a in (left, right):
            s.line((a, y + sign * root), (a, y + sign * tip), THICK)
        s.line((left, y + sign * tip), (right, y + sign * tip), THICK)
        s.line((left - 4, y + sign * pitch), (right + 4, y + sign * pitch), AXIS)
    s.line((left, y + bore), (right, y + bore), THICK)
    s.text(x, y + tip + 42.0, "A-A", 5)
    s.dim((left, y + tip), (right, y + tip), y + tip + 16)
    dt2_txt = fmt_keyway_depth(g["bore_d"] + t2_mm, int(round(key["width"])), is_hub=True)
    s.dim((right, y - bore), (right, y + bore + t2), right + 14, dt2_txt, True)
    s.rough(x + 1, y - bore, "1.6")
    s.rough(left + 4, y + tip, "1.6")
    if web:
        if pcd is not None:
            s.dim((x - tw, y - lo), (x + tw, y - lo), y - pcd_s / 2.0 - 6)
        s.dim((x - tw, y + hub), (x + tw, y + hub), y + tip + 26.0)
        s.dim((right, y - hub), (right, y + hub), right + 30, f"φ{fmt_clean(web['hub_od'], 1)}", True)
        s.dim((right, y - rim), (right, y + rim), right + 44, f"φ{fmt_clean(web['rim_id'], 1)}", True)
    s.details.update(key_t2_mm=round(t2_mm, 4), root_diameter_mm=g["df"], web_pcd_mm=pcd)


def gear(s, cad, path, eng=None, prefix="TC-B43"):
    return compose_gear(s, cad, "gear_4", path, eng=eng, prefix=prefix, section_fn=gear_section)


def bom_rows(cad, bom, eng=None, prefix="TC-B43"):
    """Consolidate identical fasteners, split the casting and retain external items."""
    rows = []
    remaining = {item["item"]: item for item in bom}
    p_mat, p_ht, _ = _mat_label(eng, "pinion_material", "40Cr", "调质", 265)
    g_mat, g_ht, _ = _mat_label(eng, "gear_material", "45钢", "正火", 195)
    s_mat, s_ht, _ = _mat_label(eng, "shaft", "40Cr", "调质", 265)

    def add(keys, name, material, note="", code=None, qty_override=None):
        if isinstance(keys, str):
            keys = [keys]
        present = [k for k in keys if k in remaining]
        if keys and not present and qty_override is None:
            return
        qty = qty_override if qty_override is not None else (sum(remaining.pop(key)["qty"] for key in present) if present else 1)
        n = len(rows) + 1
        rows.append({"序号": str(n), "代号": code or f"{prefix}-02-{n:02d}", "名称": name,
                     "数量": str(qty), "材料": material, "备注": note})

    h_mat = str(cad.get("housing", {}).get("material", "HT200"))
    add("housing", "箱座", h_mat)
    add([], "箱盖", h_mat)
    add("shaft_I", "高速齿轮轴", s_mat, s_ht, f"{prefix}-01-01")
    add("shaft_II", "中间轴", s_mat, s_ht, f"{prefix}-02-S2")
    add("shaft_III", "输出轴", s_mat, s_ht)
    add("gear_2", "高速级大齿轮", g_mat, g_ht)
    add("gear_3", "低速级小齿轮", p_mat, p_ht)
    add("gear_4", "低速级大齿轮", g_mat, g_ht, f"{prefix}-02-04")
    brg_label = "圆锥滚子轴承" if cad.get("gear_type") == "helical" else "深沟球轴承"
    for k in ("shaft_I", "shaft_II", "shaft_III"):
        add(k + "_bearing", brg_label, "GCr15", "外购", cad["bearings"][k][0]["designation"])
    design = cad["housing"].get("support_design")
    if design:
        for seat in design["supports"]:
            for end in seat["ends"]:
                code = end["code"]
                if code not in remaining:
                    raise ValueError("Missing cap BOM entry "+code)
                add(code, ("透盖" if end["through"] else "闷盖")+code[3:],
                    h_mat, "φ{:g}".format(end["register_d"]), f"{prefix}-{code}")
        screw = design["fastener"]
        screw_keys = [k for k in remaining if k.startswith("cap_screw_")]
        if len(screw_keys) != sum(len(p["holes"])*len(p["ends"]) for p in design["supports"]):
            raise ValueError("Cap fastener count differs from hole pattern")
        add(screw_keys, "端盖螺钉", "钢", f"M{screw['od']:g}×{screw['bolt_len']:g}")
    else:
        add("end_caps", "轴承端盖", h_mat, "含透盖、闷盖")
    # No shim solids in this assembly. Keep the design allowance in the notes.
    add("sleeve_2_spacer_1", "中间轴左套筒", "45钢")
    add("thrust_ring", "止推环", "45钢")
    add("sleeve_2_spacer_R", "中间轴右套筒", "45钢")
    add("sleeve_3_spacer_R", "输出轴套筒", "45钢")
    for name, label_cn in [("input_coupling", "输入端"), ("gear_2_hub", "高速大轮"),
                           ("gear_3_hub", "低速小轮"), ("gear_4_hub", "低速大轮"),
                           ("output_coupling", "输出端")]:
        k = name + "_key"
        spec = remaining[k]["spec"]
        add(k, label_cn + "平键", "45钢", f"{spec['b_mm']:g}×{spec['h_mm']:g}×{spec['L_mm']:g}", "GB/T 1096")
    hw = cad.get("hardware", {})
    b1 = hw.get("bolt_1", {"od": 10, "length": 40})
    p1 = hw.get("pin_1", {"od": 8, "length": 24})
    iscr = hw.get("insp_screw_1", {"od": 6, "length": 14})
    jscr = hw.get("jacking_screw_1", {"od": 8, "length": 14})
    for prefix_k, desc, material, note in [
            ("bolt_", "六角头螺栓", "钢", f"M{int(round(b1['od']))}×{int(round(b1['length']))}"),
            ("washer_", "平垫圈", "钢", f"{int(round(b1['od']))}"),
            ("nut_", "六角螺母", "钢", f"M{int(round(b1['od']))}"),
            ("pin_", "定位销", "45钢", f"φ{int(round(p1['od']))}×{int(round(p1['length']))}"),
            ("insp_screw_", "视孔盖螺钉", "钢", f"M{int(round(iscr['od']))}×{int(round(iscr['length']))}"),
            ("jacking_screw_", "起盖螺钉", "钢", f"M{int(round(jscr['od']))}")]:
        add([k for k in remaining if k.startswith(prefix_k)], desc, material, note)
    add("inspection_cover", "视孔盖", "Q235")
    add("inspection_gasket", "视孔盖垫片", "耐油橡胶")
    add("breather", "通气器", "钢")
    add("drain_plug", "放油螺塞", "钢")
    add("drain_gasket", "放油垫圈", "铜")
    add("oil_dipstick", "油标尺", "钢")
    add("seal_L", "输入端油封", "丁腈橡胶")
    add("seal_R", "输出端油封", "丁腈橡胶")
    # Drive train procurement items remain in the project BOM, outside the reducer.
    for key in ("input_coupling", "output_coupling", "motor"):
        remaining.pop(key, None)
    if remaining:
        for rk in list(remaining.keys()):
            add(rk, rk, "标准件")
    return rows


def split_faces(s, case, point):
    # The binary STL supplied with the NX part has coplanar triangles exactly
    # on Y=0. Union them in XZ, retaining the inner rings of all drilled holes.
    triangles = np.fromfile(case/"cad/housing_base.stl",dtype="3f4,(3,3)f4,u2",offset=84)["f1"]
    planar = triangles[(abs(triangles[:,:,1])<1e-4).all(axis=1)][:,:,[0,2]]
    faces = shapely.get_parts(shapely.union_all(shapely.polygons(planar.astype(float))))
    if len(faces)!=6 or sum(len(p.interiors) for p in faces)!=6:
        raise ValueError("Unexpected split flange topology")
    for face in faces:
        def ring(poly):
            return [point(x,z) for x,z in list(poly.coords)[:-1]]
        s.hatch(ring(face.exterior),[ring(i) for i in face.interiors],2.1)
    s.details.update(split_area_mm2=round(sum(f.area for f in faces),3),split_face_count=len(faces))


def balloon(s, number, target, center):
    p = Vec2(center)
    s.line(target, p + (Vec2(target) - p).normalize(4.5))
    s.m.add_circle(p, 4.5, dxfattribs={"layer": THIN})
    s.m.add_circle(target, 0.65, dxfattribs={"layer": THICK})
    s.text(*center, str(number), 3.6)


def assembly(s, cad, path, case, eng, bom, prefix="TC-B43"):
    h = cad["housing"]
    top, base = 301, 377
    scale = s.scale
    width = h["envelope"]["L_mm"]
    depth = s.views["top"]["bbox"]["height"]
    height = s.views["main"]["bbox"]["height"]
    if abs(depth - s.views["side"]["bbox"]["width"]) > 0.25 or abs(
            height - s.views["side"]["bbox"]["height"]) > 0.25:
        raise ValueError("Assembly projection axes disagree")
    side_x = min(575.0, 651.0 - depth * scale / 2.0 - 18.0)
    left = min(218.0, side_x - depth * scale / 2.0 - 24.0 - width * scale)
    if left < 197:
        raise ValueError("Insufficient clearance for left-side dimensions and leaders")
    x0 = left - (h["x_min"] - h["flange_width"]) * scale
    axis = base + h["base_height"] * scale
    from assembly_sections import local_sections, gear_pairs
    projected = {}
    s.nx("main", (left + width * scale / 2, base + height * scale / 2), projected=projected)
    s.nx("side", (side_x, base + height * scale / 2), projected=projected)
    z_min = min(seg["x_start_mm"] for shaft in cad["shafts"].values() for seg in shaft["segments"])
    z_max = max(seg["x_start_mm"] + seg["length_mm"] for shaft in cad["shafts"].values() for seg in shaft["segments"])
    if abs(z_max - z_min - depth) > .25:
        raise ValueError("Shaft extents do not match projected assembly depth")
    s.nx("top", (left + width * scale / 2, top - depth * scale / 2), projected=projected)
    wheels = local_sections(s, case, cad, projected, x0, axis, side_x, (z_min+z_max)/2, THICK)
    def point(x, z):
        return (x0 + x * scale, top - (z-z_min) * scale)
    split_faces(s, case, point)
    gear_pairs(s, cad, projected, wheels, point, THICK, THIN, AXIS)
    s.details["review_required"] = ["endcap_retention_fit", "bearing_representation",
                                    "shim_stack", "section_and_leader_readback"]
    for key in cad["hardware"].values():
        if key["kind"] == "key" and key["connection"].endswith("_hub"):
            u, v = point(key["axis"], key["z"])
            w, l = key["width"] * scale, key["length"] * scale
            s.m.add_lwpolyline([(u - w / 2, v - w / 2, 0), (u - w / 2, v - l + w / 2, 1),
                                (u + w / 2, v - l + w / 2, 0), (u + w / 2, v - w / 2, 1)],
                               format="xyb", close=True, dxfattribs={"layer": "细虚线", "ltscale": .3})
    s.details["overall_mm"] = [width, depth, height]
    parts = s.views["top"]["retained"]
    expect = {k.lower() for k in cad["expected_solids"]}
    if set(parts) | set(s.views["top"]["blanked"]) != expect or len(parts) < 25:
        raise ValueError("NX assembly component mismatch")
    # Dynamic shaft centerlines (no hardcoded [0, 62, 62] / [294, 294])
    a1, a2 = cad["a1"], cad["a2"]
    shaft_specs = [
        (0.0, cad["shafts"]["shaft_I"], 38.0),
        (a1, cad["shafts"]["shaft_II"], 43.0),
        (a1 + a2, cad["shafts"]["shaft_III"], 48.0),
    ]
    for X, sh_obj, rad in shaft_specs:
        cx = x0 + scale * X
        z_s = min(float(seg["x_start_mm"]) for seg in sh_obj["segments"])
        z_e = z_s + float(sh_obj["total_length_mm"])
        s.cross(cx, axis, rad * scale + 4)
        s.line(point(X, z_s - 10.0), point(X, z_e + 10.0), AXIS)
    s.line((side_x - depth * scale / 2 - 6, axis), (side_x + depth * scale / 2 + 6, axis), AXIS)

    vx_m = x0 + cad["hardware"]["breather"]["axis"] * scale
    bath = h["oil_bath"]
    if not bath["floor_mm"] < bath["oil_level_mm"] < 0:
        raise ValueError("Invalid oil level relative to shaft centre")
    oil_y = axis + bath["oil_level_mm"] * scale
    s.details["oil_height_above_base_mm"] = h["base_height"] + bath["oil_level_mm"]
    s.line((x0+(h["x_min"]+h["wall_thickness"])*scale, oil_y),
           (x0+(h["x_max"]-h["wall_thickness"])*scale, oil_y), AXIS)

    # Four required assembly dimension classes directly on views
    shaft_xs = [0.0, a1, a1 + a2]
    for i, (a, b) in enumerate(zip(shaft_xs, shaft_xs[1:]), 1):
        fa_txt = fmt_center_dist(b - a, f"a{i}")
        starts = [min(seg["x_start_mm"] for seg in cad["shafts"][key]["segments"])
                  for key in ("shaft_I","shaft_II","shaft_III")]
        s.dim(point(a, starts[i-1]), point(b, starts[i]), 321, fa_txt)
    s.dim((left, base), (left + width * scale, base), 362)
    s.dim((left, base), (vx_m, base + height * scale), left-7, vertical=True)
    side_right = side_x + depth*scale/2
    s.dim((side_x, base), (side_right, axis), side_right+9, vertical=True)
    feet_x = sorted({x for x,z in h["feet"]})
    feet_z = sorted({z for x,z in h["feet"]})
    s.dim((x0+feet_x[0]*scale, base), (x0+feet_x[-1]*scale, base), 370)
    s.dim((side_x+((z_min+z_max)/2-feet_z[-1])*scale, base),
          (side_x+((z_min+z_max)/2-feet_z[0])*scale, base), 368)
    s.dim((side_x - depth * scale / 2, axis - 7.5), (side_x + depth * scale / 2, axis - 5), 358)
    title_y = min(572.0, max(541.0, base + height * scale + 32.0))
    s.text(left + width * scale / 2.0, title_y, "主视图（含局部剖）", 5)
    s.text(side_x, title_y, "右视图（输出轴支承局部剖）", 5)
    s.text(left + width * scale / 2.0, 342, "俯视图（拆去箱盖及上部附件）", 4.6)

    g1 = cad["gears"]["gear_1"]
    g2 = cad["gears"]["gear_2"]
    g3 = cad["gears"]["gear_3"]
    g4 = cad["gears"]["gear_4"]
    b1 = cad["bearings"]["shaft_I"][0]
    b2 = cad["bearings"]["shaft_II"][0]
    b3 = cad["bearings"]["shaft_III"][0]
    sh1 = cad["shafts"]["shaft_I"]
    sh2 = cad["shafts"]["shaft_II"]
    sh3 = cad["shafts"]["shaft_III"]
    rows_bom = bom_rows(cad, bom, eng=eng, prefix=prefix)

    # 100% BOM-to-balloon coverage with NonCrossingBalloonPlacer
    # Anchor map for every possible BOM item name
    z1_s = min(float(sg["x_start_mm"]) for sg in sh1["segments"])
    z2_s = min(float(sg["x_start_mm"]) for sg in sh2["segments"])
    z3_s = min(float(sg["x_start_mm"]) for sg in sh3["segments"])
    anchor_by_name = {
        "箱座": ("main_right", (left + 0.88 * width * scale, base + 0.25 * h["base_height"] * scale)),
        "箱盖": ("main_top", (left + 0.78 * width * scale, base + (h["base_height"] + 0.55 * h["cover_height"]) * scale)),
        "高速齿轮轴": ("top_left", point(-.32*sh1["segments"][0]["diameter_mm"], z1_s + 22.0)),
        "中间轴": ("top_left", point(a1, 0.5 * (g2["x_center_mm"] + g3["x_center_mm"]))),
        "高速级大齿轮": ("top_left", point(a1 - 0.2 * g2["da"], g2["x_center_mm"])),
        "低速级小齿轮": ("top_left", point(a1 - 0.2 * g3["da"], g3["x_center_mm"])),
        "低速级大齿轮": ("top_right", point(a1 + a2 + 0.25 * g4["da"], g4["x_center_mm"])),
        "轴承端盖": ("top_bottom", point(a1 + a2 + .4*b3["D"], h["z_max"] + 14.0)),
        "高速大轮平键": ("top_left", point(a1, g2["x_center_mm"] - 6.0)),
        "低速小轮平键": ("top_left", point(a1, g3["x_center_mm"] + 6.0)),
        "低速大轮平键": ("top_right", point(a1 + a2, g4["x_center_mm"] + 8.0)),
    }
    hw = cad["hardware"]
    def front_target(part, dx=0, dy=0):
        item = hw[part]
        return (x0+(item["axis"]+dx)*scale, axis+(item["y"]+dy)*scale)
    if h.get("support_design"):
        design = h["support_design"]
        s.details["review_required"].extend(design["review"])
        for seat in design["supports"]:
            for end in seat["ends"]:
                name = ("透盖" if end["through"] else "闷盖")+end["code"][3:]
                rail = "top_left" if seat["shaft"]=="shaft_I" else "top_right"
                if end["side"]=="R":
                    rail = "top_bottom"
                shift = (-1 if rail=="top_left" else 1)*seat["seat_d"]*.4
                anchor_by_name[name] = (rail, point(seat["axis"]+shift,
                                                     (end["outside"]+end["seat"])/2))
        anchor_by_name["端盖螺钉"] = ("main_right", front_target("cap_screw_EC-3R_3"))
        for seat in design["supports"]:
            for dx,dy in seat["holes"]:
                s.cross(x0+(seat["axis"]+dx)*scale,axis+dy*scale,
                        scale*design["fastener"]["flats"]*.65+1)
    for name, part, dx, dy, rail in [
        ("通气器","breather",5,18,"main_top"),
        ("视孔盖","inspection_cover",0,hw["inspection_cover"]["length"]/2,"main_top"),
        ("视孔盖垫片","inspection_gasket",.42*hw["inspection_gasket"]["lx"],hw["inspection_gasket"]["length"]/2,"main_top"),
        ("视孔盖螺钉","insp_screw_1",0,hw["insp_screw_1"]["head"]/2,"main_top"),
        ("放油螺塞","drain_plug",3,0,"main_left"),
        ("放油垫圈","drain_gasket",hw["drain_gasket"]["length"]/2,7,"main_left"),
        ("油标尺","oil_dipstick",hw["oil_dipstick"]["length"]*.75,0,"main_right"),
        ("六角头螺栓","bolt_1",0,hw["bolt_1"]["head"]/2,"main_bolt"),
        ("六角螺母","nut_1",.4*hw["nut_1"]["flats"],hw["nut_1"]["length"]/2,"main_bolt"),
        ("平垫圈","washer_1",.38*hw["washer_1"]["od"],hw["washer_1"]["length"]/2,"main_bolt"),
    ]:
        anchor_by_name[name] = (rail, front_target(part, dx, dy))
    for name, part, rail in [("输出端平键","key_output_coupling_1","top_bottom"),
                             ("输入端平键","key_input_coupling_1","top_left")]:
        k = hw[part]
        anchor_by_name[name] = (rail, point(k["axis"], k["z"]+k["length"]/2))
    anchor_by_name["输出轴"] = ("top_right", point(a1+a2+.3*sh3["segments"][-1]["diameter_mm"], z_max-12))
    for name, part, rail in [("输入端油封","seal_L","top_left"),("输出端油封","seal_R","top_bottom"),
                             ("中间轴左套筒","sleeve_2_spacer_1","top_left"),
                             ("中间轴右套筒","sleeve_2_spacer_R","top_bottom"),
                             ("输出轴套筒","sleeve_3_spacer_R","top_right"),
                             ("止推环","thrust_ring","top_right")]:
        item = hw[part]
        anchor_by_name[name] = (rail, point(item["axis"]+(item["od"]+item["bore"])/4,
                                            item["z"]+item["length"]/2))
    anchor_by_name["定位销"] = ("top_left", point(hw["pin_1"]["axis"], hw["pin_1"]["z"]))
    anchor_by_name["起盖螺钉"] = ("main_bolt", front_target("jacking_screw_1",0,hw["jacking_screw_1"]["head"]/2))
    brg_label = "圆锥滚子轴承" if cad.get("gear_type") == "helical" else "深沟球轴承"
    brg_pts = [
        point(-.25*(b1["d"]+b1["D"]), b1["x_pos"]),
        point(a1-.25*(b2["d"]+b2["D"]), b2["x_pos"]),
        point(a1+a2+.25*(b3["d"]+b3["D"]), b3["x_pos"]),
    ]
    brg_idx = 0
    balloon_items = []
    for r_row in rows_bom:
        num = int(r_row["序号"])
        nm = r_row["名称"]
        if nm == brg_label:
            rail = "top_left" if brg_idx < 2 else "top_right"
            tgt = brg_pts[min(brg_idx, 2)]
            brg_idx += 1
        else:
            rail, tgt = anchor_by_name[nm]
        balloon_items.append({"number": num, "target": tgt, "rail": rail})

    top_box = s.boxes["top"]
    top_left_x = max(36.0, top_box["xmin"] - 16.0)
    top_right_x = min(474.0, top_box["xmax"] + 16.0)
    top_view_bottom = max(78.0, top_box["ymin"] - 16.0)
    main_left_x = max(180.0, left - 16.0)
    main_right_x = min(side_x - depth * scale / 2.0 - 10.0, left + width * scale + 16.0)
    v_lo = max(76.0, min(top_box["ymin"] - 10.0, 120.0))
    v_hi = min(330.0, max(top_box["ymax"] + 12.0, 290.0))
    rails_cfg = {
        "main_bolt": {"axis":"y", "fixed":main_left_x, "span":(axis-22,axis+22)},
        "main_top": {"axis": "x", "fixed": min(560.0, base + height * scale + 18.0), "span": (left - 10.0, left + width * scale + 25.0)},
        "main_right": {"axis": "y", "fixed": main_right_x, "span": (base + 10.0, axis - 8.0)},
        "main_left": {"axis": "y", "fixed": main_left_x, "span": (base + 6.0, base + 40.0)},
        "top_left": {"axis": "y", "fixed": top_left_x, "span": (v_lo, v_hi)},
        "top_right": {"axis": "y", "fixed": top_right_x, "span": (v_lo, v_hi)},
        "top_bottom": {"axis": "x", "fixed": top_view_bottom, "span": (max(185.0, top_box["xmin"]), min(450.0, top_box["xmax"]))},
    }
    placed_balloons = NonCrossingBalloonPlacer.place(balloon_items, rails=rails_cfg, radius=4.5, min_pitch=10.8)
    for pb in placed_balloons:
        balloon(s, pb["number"], pb["target"], pb["center"])
    s.details["bom_balloon_coverage"] = f"{len(placed_balloons)}/{len(rows_bom)}"
    s.details["leader_crossings"] = NonCrossingBalloonPlacer.count_crossings(placed_balloons)

    modules = eng["modules"]
    ratios = modules["M03_ratio_allocation"]["summary"]
    vb = ratios.get("vbelt")
    power = modules["M04_shaft_powers"]["summary"]["P_I"]
    speed = modules["M05_shaft_speeds"]["summary"]["n_I"]
    tech_rows = [
        ("传递功率 / kW", f"{power:.3f}"),
        ("输入轴转速 / (r/min)", f"{speed:g}"),
        ("减速器传动比", f"{ratios.get('i_reducer', ratios['i_total']):.3f}"),
        ("总传动比", f"{ratios['i_total']:.3f}"),
    ]
    if vb:
        tech_rows.extend([
            ("V 带型号及根数", f"{vb['belt_type']} 型  ×  {vb['z']} 根"),
            ("基准带长 / mm", f"{vb['L_d_mm']:g}"),
            ("带轮基准直径 / mm", f"{vb['d_d1_mm']:g} / {vb['d_d2_mm']:g}"),
            ("带传动中心距 / mm", f"{vb['a_mm']:g}"),
            ("带传动比", f"{vb['i_actual']:g}"),
        ])
    tech_rows.append(("外廓 L×W×H / mm", f"{width:g} × {depth:g} × {height:g}"))
    s.table(43, 562, 130, "技术特性表", tech_rows, 10)
    b1d = int(round(cad["bearings"]["shaft_I"][0]["d"]))
    b2d = int(round(cad["bearings"]["shaft_II"][0]["d"]))
    b3d = int(round(cad["bearings"]["shaft_III"][0]["d"]))
    b1D = int(round(cad["bearings"]["shaft_I"][0]["D"]))
    b2D = int(round(cad["bearings"]["shaft_II"][0]["D"]))
    b3D = int(round(cad["bearings"]["shaft_III"][0]["D"]))
    g2d = int(round(cad["gears"]["gear_2"]["bore_d"]))
    g4d = int(round(cad["gears"]["gear_4"]["bore_d"]))
    # GB/T 1800.2-2020: Single-sided bands for rolling bearings ONLY (never H7/k6); bilateral H7/k6 for gear bores
    s.table(486, 296, 146, "装配配合与精度表", [
        ("I轴轴承(轴颈/座孔)", f"{format_bearing_fit(b1d, 'shaft')} / {format_bearing_fit(b1D, 'housing')}"),
        ("II轴轴承(轴颈/座孔)", f"{format_bearing_fit(b2d, 'shaft')} / {format_bearing_fit(b2D, 'housing')}"),
        ("III轴轴承(轴颈/座孔)", f"{format_bearing_fit(b3d, 'shaft')} / {format_bearing_fit(b3D, 'housing')}"),
        ("中间轴齿轮孔轴配合", format_gear_fit(g2d, "H7/k6")),
        ("输出轴齿轮孔轴配合", format_gear_fit(g4d, "H7/k6")),
        ("端盖止口配合", "待核对止口与座孔尺寸"),
    ], 10)
    env = h["envelope"]
    fx = sorted({round(p[0], 1) for p in h["feet"]})
    fz = sorted({round(p[1], 1) for p in h["feet"]})
    span_x = round(fx[-1] - fx[0], 1) if len(fx) >= 2 else env["L_mm"]
    span_z = round(fz[-1] - fz[0], 1) if len(fz) >= 2 else env["W_mm"]
    s.table(486, 199, 146, "安装尺寸", [
        ("油面距安装底面 / mm", f"{s.details['oil_height_above_base_mm']:g}"),
        ("箱体 L×W×H / mm", f"{env['L_mm']:g} × {env['W_mm']:g} × {env['H_mm']:g}"),
        ("轴线中心高 / mm", f"{h['base_height']:g}"),
        ("地脚螺栓孔", f"4-φ{int(round(h['bolt_diameter']))}"),
        ("地脚孔中心距 / mm", f"{span_x:g} × {span_z:g}"),
    ], 10)
    hand_note = (
        f"齿轮旋向：I级 {_hand_label_cn(g1.get('helix_hand', 'none'))}/{_hand_label_cn(g2.get('helix_hand', 'none'))}，"
        f"II级 {_hand_label_cn(g3.get('helix_hand', 'none'))}/{_hand_label_cn(g4.get('helix_hand', 'none'))}。"
    ) if cad.get("gear_type") == "helical" else "直齿圆柱齿轮啮合。"
    oil_grade = eng.get("modules", {}).get("M19_lubrication_sealing", {}).get("summary", {}).get("oil", {}).get("grade", "L-CKC 220")
    return s.finish(path, "二级圆柱齿轮减速器", f"{prefix}-00", "装配图", [
        "装配前煤油清洗各零件，清除铸件内腔残砂及毛刺；箱体内壁涂耐油防锈漆。",
        f"合箱剖分面涂密封胶（不用垫片），均匀拧紧螺栓。{hand_note}",
        f"轴承轴向调整方案待复核。注入 {oil_grade} 齿轮油约 {h['oil_bath']['recommended_oil_volume_L']:.2f} L，轴承脂填充空腔 1/3~1/2。",
        "试车：空载正反转各 1 h 运转平稳，负载试车油池温升 <=35℃，轴承温升 <=40℃，外表面涂漆并防锈包装。",
    ], rows_bom)
