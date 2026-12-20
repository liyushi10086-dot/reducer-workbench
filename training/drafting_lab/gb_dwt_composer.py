"""Compose GB-compliant native .dwg drawings using user's .dwt templates and real NX 2D views."""
from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

import ezdxf

if __package__:
    from .autocad_paths import find_accore
else:
    from autocad_paths import find_accore
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.enums import TextEntityAlignment
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

TPL_DIR = Path(__file__).resolve().parents[1] / "templates" / "CAD新模板全"
ACCORE = find_accore()
STD_SCALES = [2.0, 1.0, 0.5, 0.4, 0.25, 0.2, 0.1, 0.05]
GEOM_TYPES = {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "SPLINE", "ELLIPSE"}

for fp in (Path(r"C:\Windows\Fonts\simfang.ttf"), Path(r"C:\Windows\Fonts\simhei.ttf")):
    if fp.exists():
        try:
            font_manager.fontManager.addfont(str(fp))
        except Exception:
            pass


def _scale_label(scale: float) -> str:
    if scale >= 1.0:
        return f"{int(round(scale))}:1"
    inv = round(1.0 / scale, 2)
    if abs(inv - round(inv)) < 1e-3:
        return f"1:{int(round(inv))}"
    return f"1:{inv}"


def _dwt_to_dxf(template_name: str, work_dir: Path, tag: str) -> Path:
    src = TPL_DIR / template_name
    if not src.exists():
        raise FileNotFoundError(f"Template not found: {src}")
    dwg_tmp = work_dir / f"seed_{tag}.dwg"
    dxf_tmp = work_dir / f"seed_{tag}.dxf"
    scr_tmp = work_dir / f"seed_{tag}.scr"
    if dxf_tmp.exists():
        dxf_tmp.unlink()
    shutil.copy2(src, dwg_tmp)
    scr_tmp.write_text(f'_.DXFOUT\n"{dxf_tmp}"\n16\n_.QUIT\n_Y\n', encoding="ascii")
    proc = subprocess.run(
        [str(ACCORE), "/i", str(dwg_tmp), "/s", str(scr_tmp), "/l", "en-US"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0 or not dxf_tmp.exists():
        raise RuntimeError(f"Failed to convert {template_name} to DXF: rc={proc.returncode}")
    return dxf_tmp


def _dxf_to_dwg(dxf_path: Path, dwg_path: Path, work_dir: Path, tag: str) -> None:
    if dwg_path.exists():
        dwg_path.unlink()
    ascii_dxf = work_dir / f"out_{tag}.dxf"
    ascii_dwg = work_dir / f"out_{tag}.dwg"
    scr_tmp = work_dir / f"save_{tag}.scr"
    shutil.copy2(dxf_path, ascii_dxf)
    if ascii_dwg.exists():
        ascii_dwg.unlink()
    scr_tmp.write_text(f'_.SAVEAS\n2013\n"{ascii_dwg}"\n_.QUIT\n_Y\n', encoding="ascii")
    proc = subprocess.run(
        [str(ACCORE), "/i", str(ascii_dxf), "/s", str(scr_tmp), "/l", "en-US"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0 or not ascii_dwg.exists():
        raise RuntimeError(f"Failed to save native DWG: rc={proc.returncode}\n{proc.stdout[-800:]}")
    dwg_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ascii_dwg, dwg_path)


def _render_png(doc, png_path: Path) -> None:
    plt.rcParams["font.sans-serif"] = ["FangSong", "SimHei", "Microsoft YaHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(13, 9), dpi=180)
    ax = fig.add_axes([0.02, 0.02, 0.96, 0.96])
    ctx = RenderContext(doc)
    cfg = Configuration.defaults().with_changes(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.BLACK,
    )
    out = MatplotlibBackend(ax)
    Frontend(ctx, out, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    fig.savefig(str(png_path), dpi=180)
    plt.close(fig)


def _rot_pt(x: float, y: float, deg: int) -> tuple[float, float]:
    d = deg % 360
    if d == 0:
        return (x, y)
    if d == 90:
        return (-y, x)
    if d == 180:
        return (-x, -y)
    if d == 270:
        return (y, -x)
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return (x * c - y * s, x * s + y * c)


def _extract_raw_entities(raw_dxf: Path, rotate_deg: int = 0) -> dict[str, Any]:
    raw_doc = ezdxf.readfile(str(raw_dxf))
    raw_ents = [e for e in raw_doc.modelspace() if e.dxftype() in GEOM_TYPES]
    if not raw_ents:
        for lay in raw_doc.layouts:
            if lay.name != "Model":
                cand = [e for e in lay if e.dxftype() in GEOM_TYPES]
                if cand:
                    raw_ents = cand
                    break
    # Exclude NX CGM auto-centerlines (ACI color 8) so +6.5 mm extensions do not inflate 2D bbox
    outline_ents = [e for e in raw_ents if e.dxf.get("color", 256) != 8]
    if outline_ents:
        raw_ents = outline_ents
    pts: list[tuple[float, float]] = []
    for e in raw_ents:
        t = e.dxftype()
        if t == "LINE":
            pts.extend([_rot_pt(e.dxf.start.x, e.dxf.start.y, rotate_deg), _rot_pt(e.dxf.end.x, e.dxf.end.y, rotate_deg)])
        elif t in ("CIRCLE", "ARC"):
            cx, cy = _rot_pt(e.dxf.center.x, e.dxf.center.y, rotate_deg)
            r = e.dxf.radius
            pts.extend([(cx - r, cy - r), (cx + r, cy + r)])
        elif t == "LWPOLYLINE":
            pts.extend([_rot_pt(p[0], p[1], rotate_deg) for p in e.get_points("xy")])
        elif t == "SPLINE":
            pts.extend([_rot_pt(p[0], p[1], rotate_deg) for p in e.control_points])
        elif t == "ELLIPSE":
            cx, cy = _rot_pt(e.dxf.center.x, e.dxf.center.y, rotate_deg)
            r = math.hypot(e.dxf.major_axis.x, e.dxf.major_axis.y)
            pts.extend([(cx - r, cy - r), (cx + r, cy + r)])
    rx0, ry0 = min(p[0] for p in pts), min(p[1] for p in pts)
    rx1, ry1 = max(p[0] for p in pts), max(p[1] for p in pts)
    return {
        "entities": raw_ents,
        "rotate_deg": rotate_deg,
        "rx0": rx0, "ry0": ry0, "rx1": rx1, "ry1": ry1,
        "rw": max(1e-3, rx1 - rx0), "rh": max(1e-3, ry1 - ry0),
    }


def _place_view_entities(
    msp,
    view_data: dict[str, Any],
    ox: float,
    oy: float,
    scale: float,
) -> dict[str, Any]:
    rx0, ry0 = view_data["rx0"], view_data["ry0"]
    rot = view_data["rotate_deg"]

    def tr(x: float, y: float) -> tuple[float, float]:
        rx, ry = _rot_pt(x, y, rot)
        return (ox + (rx - rx0) * scale, oy + (ry - ry0) * scale)

    count = 0
    circles: list[tuple[float, float, float]] = []
    for e in view_data["entities"]:
        t = e.dxftype()
        if t == "LINE":
            msp.add_line(tr(e.dxf.start.x, e.dxf.start.y), tr(e.dxf.end.x, e.dxf.end.y), dxfattribs={"layer": "粗实线"})
            count += 1
        elif t == "CIRCLE":
            c = tr(e.dxf.center.x, e.dxf.center.y)
            r = e.dxf.radius * scale
            msp.add_circle(c, r, dxfattribs={"layer": "粗实线"})
            circles.append((c[0], c[1], r))
            count += 1
        elif t == "ARC":
            c = tr(e.dxf.center.x, e.dxf.center.y)
            r = e.dxf.radius * scale
            sa = (e.dxf.start_angle + rot) % 360.0
            ea = (e.dxf.end_angle + rot) % 360.0
            msp.add_arc(c, r, sa, ea, dxfattribs={"layer": "粗实线"})
            count += 1
        elif t == "LWPOLYLINE":
            pl_pts = [tr(p[0], p[1]) for p in e.get_points("xy")]
            if pl_pts:
                msp.add_lwpolyline(pl_pts, close=bool(e.closed), dxfattribs={"layer": "粗实线"})
                count += 1
        elif t == "SPLINE":
            cpts = [tr(p[0], p[1]) for p in e.control_points]
            if len(cpts) >= 2:
                try:
                    msp.add_open_spline(cpts, degree=min(3, len(cpts) - 1), dxfattribs={"layer": "粗实线"})
                except Exception:
                    msp.add_lwpolyline(cpts, dxfattribs={"layer": "粗实线"})
                count += 1
        elif t == "ELLIPSE":
            c = tr(e.dxf.center.x, e.dxf.center.y)
            mx, my = _rot_pt(e.dxf.major_axis.x, e.dxf.major_axis.y, rot)
            msp.add_ellipse(c, (mx * scale, my * scale, 0.0), e.dxf.ratio, e.dxf.start_param, e.dxf.end_param, dxfattribs={"layer": "粗实线"})
            count += 1

    pw = view_data["rw"] * scale
    ph = view_data["rh"] * scale
    return {
        "xmin": ox, "ymin": oy, "xmax": ox + pw, "ymax": oy + ph,
        "width": pw, "height": ph, "cx": ox + pw / 2.0, "cy": oy + ph / 2.0,
        "count": count, "circles": circles,
    }


def _sheet_dims(template_name: str) -> tuple[float, float]:
    for name_prefix, dims in (
        ("A0", (1189.0, 841.0)), ("A1", (841.0, 594.0)),
        ("A2", (594.0, 420.0)), ("A3", (420.0, 297.0)), ("A4", (297.0, 210.0)),
    ):
        if template_name.upper().startswith(name_prefix):
            return dims
    return (420.0, 297.0)


def _apply_titleblock_and_bom(
    doc,
    msp,
    title_attrs: dict[str, str],
    scale: float,
    bom_rows: list[dict[str, str]] | None,
) -> tuple[float, float] | None:
    tb_pos = None
    merged_attrs = dict(title_attrs)
    merged_attrs["比例"] = _scale_label(scale)
    cell_limits = {"设计": (11.5, 3.0), "材料": (40.0, 4.8), "比例": (10.5, 3.4), "名称": (36.0, 4.5), "图号": (40.0, 4.5)}
    note_style = "长仿宋体" if "长仿宋体" in doc.styles else "Standard"
    for e in msp.query("INSERT"):
        if e.dxf.name == "标题栏填写":
            tb_pos = (float(e.dxf.insert.x), float(e.dxf.insert.y))
            for att in e.attribs:
                tag_name = att.dxf.tag
                if tag_name in merged_attrs:
                    txt = str(merged_attrs[tag_name])
                    att.dxf.text = txt
                    att.dxf.style = note_style
                    att.dxf.width = 0.7
                    att.dxf.halign = 1
                    att.dxf.insert = att.dxf.align_point
                    max_w, base_h = cell_limits.get(tag_name, (36.0, 4.5))
                    est_w = max(1.0, sum(1.0 if ord(ch) > 127 else 0.6 for ch in txt)) * base_h * 0.7
                    att.dxf.height = round(min(base_h, base_h * (max_w / max(max_w, est_w))), 2)

    if bom_rows and tb_pos is not None and "明细表头" in doc.blocks and "明细表" in doc.blocks:
        bom_x = tb_pos[0]
        bom_y = tb_pos[1] + 56.0
        col_x = {"序号": 5.0, "代号": 31.0, "名称": 73.0, "数量": 102.0, "材料": 130.0, "备注": 165.0}
        col_w = {"序号": 9.0, "代号": 38.0, "名称": 38.0, "数量": 14.0, "材料": 36.0, "备注": 26.0}
        msp.add_blockref("明细表头", (bom_x, bom_y), dxfattribs={"layer": "图框标题栏-细线"})
        for row_idx, rdata in enumerate(bom_rows, 1):
            ry = bom_y + row_idx * 8.0
            row_ins = msp.add_blockref("明细表", (bom_x, ry), dxfattribs={"layer": "图框标题栏-细线"})
            vals = {
                "序号": str(rdata.get("序号", row_idx)),
                "代号": str(rdata.get("代号", "")),
                "名称": str(rdata.get("名称", "")),
                "数量": str(rdata.get("数量", "1")),
                "材料": str(rdata.get("材料", "")),
                "备注": str(rdata.get("备注", "")),
            }
            row_ins.add_auto_attribs(vals)
            for att in row_ins.attribs:
                att.dxf.style = note_style
                txt = str(att.dxf.text)
                cw = col_w.get(att.dxf.tag, 30.0)
                est_w = max(1.0, sum(1.0 if ord(ch) > 127 else 0.6 for ch in txt)) * 2.6 * 0.7
                att.dxf.height = round(min(2.6, 2.6 * (cw / max(cw, est_w))), 2)
                att.dxf.width = 0.7
                cx = bom_x + col_x.get(att.dxf.tag, 5.0)
                att.dxf.halign = 1
                att.dxf.valign = 0
                att.dxf.insert = (cx, ry + 2.2)
                att.dxf.align_point = (cx, ry + 2.2)
    return tb_pos


def compose_multiview_drawing(
    *,
    template_name: str,
    views: list[dict[str, Any]],
    out_dwg: Path,
    work_dir: Path,
    tag: str,
    title_attrs: dict[str, str],
    tech_notes: list[str],
    bom_rows: list[dict[str, str]] | None = None,
    dim_style: str = "GB",
    right_reserve_w: float = 0.0,
    feature_dims_fn: Callable[[Any, dict[str, dict[str, Any]], float, Any], None] | None = None,
) -> dict[str, Any]:
    """Compose a multi-view GB-compliant native .dwg with separated views, GB fits, and annotations."""
    work_dir.mkdir(parents=True, exist_ok=True)
    seed_dxf = _dwt_to_dxf(template_name, work_dir, tag)
    doc = ezdxf.readfile(str(seed_dxf))
    msp = doc.modelspace()
    sheet_w, sheet_h = _sheet_dims(template_name)

    parsed: dict[str, dict[str, Any]] = {}
    for v in views:
        parsed[v["role"]] = _extract_raw_entities(Path(v["dxf_path"]), int(v.get("rotate_deg", 0)))

    # Safe clear zone inside sheet frame, above bottom tech notes & left/above titleblock+BOM
    safe_xmin = 35.0
    safe_xmax = sheet_w - 25.0 - right_reserve_w
    safe_ymin = 92.0 if not bom_rows else 68.0
    if bom_rows and sheet_w >= 800.0:
        safe_xmax = min(safe_xmax, sheet_w - 205.0)
    safe_ymax = sheet_h - 25.0
    avail_w = max(80.0, safe_xmax - safe_xmin - 20.0)
    avail_h = max(80.0, safe_ymax - safe_ymin - 20.0)

    gap_x = 30.0
    gap_y = 26.0
    main_v = parsed["main"]
    side_v = parsed.get("side")
    top_v = parsed.get("top")

    scale = STD_SCALES[-1]
    for sc in STD_SCALES:
        row1_w = main_v["rw"] * sc + ((gap_x + side_v["rw"] * sc) if side_v else 0.0)
        row1_h = max(main_v["rh"] * sc, side_v["rh"] * sc if side_v else 0.0)
        col1_w = max(row1_w, top_v["rw"] * sc if top_v else 0.0)
        total_h = row1_h + ((gap_y + top_v["rh"] * sc) if top_v else 0.0)
        if col1_w <= avail_w and total_h <= avail_h:
            scale = sc
            break

    row1_w = main_v["rw"] * scale + ((gap_x + side_v["rw"] * scale) if side_v else 0.0)
    row1_h = max(main_v["rh"] * scale, side_v["rh"] * scale if side_v else 0.0)
    total_h = row1_h + ((gap_y + top_v["rh"] * scale) if top_v else 0.0)

    gx0 = safe_xmin + (safe_xmax - safe_xmin - row1_w) / 2.0
    gy_top = safe_ymin + (safe_ymax - safe_ymin + total_h) / 2.0
    row1_cy = gy_top - row1_h / 2.0

    view_bboxes: dict[str, dict[str, Any]] = {}
    main_ox = gx0
    main_oy = row1_cy - (main_v["rh"] * scale) / 2.0
    view_bboxes["main"] = _place_view_entities(msp, main_v, main_ox, main_oy, scale)

    if side_v:
        side_ox = main_ox + main_v["rw"] * scale + gap_x
        side_oy = row1_cy - (side_v["rh"] * scale) / 2.0
        view_bboxes["side"] = _place_view_entities(msp, side_v, side_ox, side_oy, scale)

    if top_v:
        top_ox = main_ox + (main_v["rw"] * scale - top_v["rw"] * scale) / 2.0
        top_oy = main_oy - gap_y - top_v["rh"] * scale
        view_bboxes["top"] = _place_view_entities(msp, top_v, top_ox, top_oy, scale)

    # Set GB dimstyle defaults cleanly (ASCII '.' decimal, no European comma)
    note_style = "长仿宋体" if "长仿宋体" in doc.styles else "Standard"
    if dim_style in doc.dimstyles:
        ds = doc.dimstyles.get(dim_style)
        ds.dxf.dimlfac = round(1.0 / scale, 6)
        ds.dxf.dimdsep = 46
        ds.dxf.dimdec = 1
        ds.dxf.dimzin = 8
        ds.dxf.dimtxsty = note_style

    if feature_dims_fn is not None:
        feature_dims_fn(msp, view_bboxes, scale, doc)

    # Tech notes in bottom-left clear zone
    note_x = 35.0
    note_y = 62.0
    msp.add_text("技术要求：", dxfattribs={"layer": "文字及注释", "style": note_style, "height": 5.0}).set_placement(
        (note_x, note_y), align=TextEntityAlignment.LEFT
    )
    for idx, line in enumerate(tech_notes, 1):
        msp.add_text(f"{idx}. {line}", dxfattribs={"layer": "文字及注释", "style": note_style, "height": 3.5}).set_placement(
            (note_x, note_y - idx * 6.5), align=TextEntityAlignment.LEFT
        )

    _apply_titleblock_and_bom(doc, msp, title_attrs, scale, bom_rows)

    composed_dxf = work_dir / f"composed_{tag}.dxf"
    doc.saveas(str(composed_dxf))
    _dxf_to_dwg(composed_dxf, out_dwg, work_dir, tag)
    png_path = out_dwg.with_suffix(".png")
    _render_png(doc, png_path)

    return {
        "out_dwg": str(out_dwg),
        "out_png": str(png_path),
        "template": template_name,
        "sheet_mm": [sheet_w, sheet_h],
        "scale": scale,
        "scale_label": _scale_label(scale),
        "imported_entities": sum(v["count"] for v in view_bboxes.values()),
        "view_bboxes": {
            k: {kk: round(vv, 3) for kk, vv in b.items() if kk in ("xmin", "ymin", "xmax", "ymax", "width", "height")}
            for k, b in view_bboxes.items()
        },
        "bom_count": len(bom_rows) if bom_rows else 0,
    }


def compose_drawing(
    *,
    template_name: str,
    raw_views_dxf: Path,
    out_dwg: Path,
    work_dir: Path,
    tag: str,
    title_attrs: dict[str, str],
    tech_notes: list[str],
    bom_rows: list[dict[str, str]] | None = None,
    dim_style: str = "GB",
) -> dict[str, Any]:
    """Backward-compatible single-DXF entry point."""
    def _default_dims(msp, view_bboxes, scale, doc):
        b = view_bboxes["main"]
        ox, oy, pw, ph = b["xmin"], b["ymin"], b["width"], b["height"]
        msp.add_line((ox - 5.0, oy + ph / 2.0), (ox + pw + 5.0, oy + ph / 2.0), dxfattribs={"layer": "细点画线"})
        ov = {"dimlfac": round(1.0 / scale, 6), "dimdsep": 46, "dimdec": 1, "dimzin": 8}
        d1 = msp.add_linear_dim(base=(ox + pw / 2.0, oy - 12.0), p1=(ox, oy), p2=(ox + pw, oy), dimstyle=dim_style, override=ov, dxfattribs={"layer": "尺寸"})
        d1.render()
        d2 = msp.add_linear_dim(base=(ox - 12.0, oy + ph / 2.0), p1=(ox, oy), p2=(ox, oy + ph), angle=90, dimstyle=dim_style, override=ov, dxfattribs={"layer": "尺寸"})
        d2.render()

    return compose_multiview_drawing(
        template_name=template_name,
        views=[{"role": "main", "dxf_path": raw_views_dxf, "rotate_deg": 0}],
        out_dwg=out_dwg,
        work_dir=work_dir,
        tag=tag,
        title_attrs=title_attrs,
        tech_notes=tech_notes,
        bom_rows=bom_rows,
        dim_style=dim_style,
        feature_dims_fn=_default_dims,
    )
