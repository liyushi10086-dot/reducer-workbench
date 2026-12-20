"""Standards-compliant GB/T 2D CAD drawing generator using ezdxf + matplotlib."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import units
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.enums import TextEntityAlignment
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

# Chinese font paths on Windows
CHINESE_FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\msyh.ttc"),
]

# Standard CAD layers per GB/T 14689 / GB/T 4457.4
CAD_LAYERS: dict[str, dict[str, Any]] = {
    "OUTLINE": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 50},
    "HIDDEN": {"color": 4, "linetype": "DASHED", "lineweight": 25},
    "CENTER": {"color": 1, "linetype": "CENTER", "lineweight": 25},
    "HATCH": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 18},
    "DIM": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 18},
    "TEXT": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 25},
    "TITLEBLOCK": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 35},
}


def _configure_matplotlib_chinese_fonts() -> str | None:
    """Register Windows Chinese fonts with matplotlib and return active font name."""
    registered_name: str | None = None
    for font_path in CHINESE_FONT_CANDIDATES:
        if font_path.exists():
            try:
                font_manager.fontManager.addfont(str(font_path))
                prop = font_manager.FontProperties(fname=str(font_path))
                if registered_name is None:
                    registered_name = prop.get_name()
            except Exception:
                continue

    font_list = ["SimHei", "Microsoft YaHei", "DejaVu Sans"]
    if registered_name and registered_name not in font_list:
        font_list.insert(0, registered_name)
    plt.rcParams["font.sans-serif"] = font_list
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["svg.fonttype"] = "path"
    return registered_name


def _unwrap_engineering_data(data: dict[str, Any] | Any) -> dict[str, Any]:
    """Accept either a dict or a Pydantic model (e.g. EngineeringDataStore)."""
    if hasattr(data, "model_dump"):
        return data.model_dump()
    if isinstance(data, dict):
        return data
    raise TypeError(f"Unsupported engineering_data type: {type(data)}")


def extract_gearbox_spec(engineering_data: dict[str, Any] | Any) -> dict[str, Any]:
    """Extract normalized gearbox CAD specification from engineering_data or gearbox_cad_spec."""
    raw = _unwrap_engineering_data(engineering_data)
    spec = dict(raw.get("cad_spec") or raw.get("gearbox_cad_spec") or raw)

    # Center distances a1, a2
    cd = spec.get("center_distances") or {}
    a1 = float(spec.get("a1") or cd.get("a1") or 125.0)
    a2 = float(spec.get("a2") or cd.get("a2") or 180.0)

    # Housing dimensions
    housing_raw = spec.get("housing") or {}
    if "envelope" in housing_raw and "bore_positions" in housing_raw:
        h = housing_raw["envelope"]
        bores = housing_raw["bore_positions"]
        housing_raw = dict(housing_raw, length=h["L_mm"], width=h["W_mm"], height=h["H_mm"],
                           wall_thickness=housing_raw["delta_mm"], bearing_bore_hs=bores["shaft_I"]["D_mm"],
                           bearing_bore_ms=bores["shaft_II"]["D_mm"], bearing_bore_ls=bores["shaft_III"]["D_mm"])
    housing = {
        "length": float(housing_raw.get("length") or (a1 + a2 + 260.0)),
        "width": float(housing_raw.get("width") or 240.0),
        "height": float(housing_raw.get("height") or 320.0),
        "wall_thickness": float(housing_raw.get("wall_thickness") or 12.0),
        "flange_thickness": float(housing_raw.get("flange_thickness") or 18.0),
        "base_thickness": float(housing_raw.get("base_thickness") or 20.0),
        "bolt_diameter": float(housing_raw.get("bolt_diameter") or 16.0),
        "bolt_count": int(housing_raw.get("bolt_count") or 6),
        "bearing_bore_hs": float(housing_raw.get("bearing_bore_hs") or 62.0),
        "bearing_bore_ms": float(housing_raw.get("bearing_bore_ms") or 80.0),
        "bearing_bore_ls": float(housing_raw.get("bearing_bore_ls") or 100.0),
    }

    if housing_raw.get("feet"):
        housing.update(feet=housing_raw["feet"],left_edge=housing_raw["x_min"]-housing_raw["flange_width"])
    # Low-speed shaft segments
    shafts = spec.get("shafts") or {}
    ls_shaft_raw = (
        shafts.get("shaft_III") or shafts.get("low_speed")
        or shafts.get("shaft_3")
        or spec.get("low_speed_shaft")
        or {}
    )
    default_ls_segments = [
        {"name": "轴端(联轴器)", "diameter": 45.0, "length": 82.0},
        {"name": "密封段", "diameter": 50.0, "length": 36.0},
        {"name": "左轴承段", "diameter": 55.0, "length": 30.0},
        {"name": "轴肩段", "diameter": 62.0, "length": 24.0},
        {"name": "低速级大齿轮段", "diameter": 68.0, "length": 78.0},
        {"name": "轴环定位段", "diameter": 76.0, "length": 18.0},
        {"name": "右轴承段", "diameter": 55.0, "length": 30.0},
    ]
    ls_segments_in = ls_shaft_raw.get("segments") or default_ls_segments
    ls_segments: list[dict[str, Any]] = []
    cur_x = 0.0
    for seg in ls_segments_in:
        if "length_mm" in seg:
            seg = dict(seg,length=seg["length_mm"],diameter=seg["diameter_mm"])
        length = float(seg["length"])
        x0 = float(seg.get("x_start", cur_x))
        x1 = float(seg.get("x_end", x0 + length))
        ls_segments.append(
            {
                "name": str(seg.get("name", "轴段")),
                "diameter": float(seg["diameter"]),
                "length": length,
                "x_start": x0,
                "x_end": x1,
            }
        )
        cur_x = x1

    ls_keyways = ls_shaft_raw.get("keyways") or [
        {"x_start": 8.0, "length": 63.0, "width": 14.0, "depth": 5.5, "shaft_d": ls_segments[0]["diameter"]},
        {"x_start": ls_segments[4]["x_start"] + 6.0 if len(ls_segments) > 4 else 178.0,
         "length": 63.0, "width": 20.0, "depth": 7.5,
         "shaft_d": ls_segments[4]["diameter"] if len(ls_segments) > 4 else 68.0},
    ]

    if "shaft_III" in shafts:
        from plugins.gearbox.catalogs import lookup_flat_key
        keys = raw.get("modules",{}).get("M16_flat_keys",{}).get("summary",{}).get("keys",{})
        ls_keyways = []
        for seg in ls_segments:
            name = {"coupling_end":"output_coupling","gear_4_wheel":"gear_4_hub"}.get(seg["name"])
            if name in keys:
                key=keys[name]
                ls_keyways.append(dict(x_start=seg["x_start"]+(seg["length"]-key["L_mm"])/2,
                    length=key["L_mm"],width=key["b_mm"],depth=lookup_flat_key(seg["diameter"])["t1_mm"],
                    shaft_d=seg["diameter"]))
    # Low-speed gear parameters
    gears = spec.get("gears") or {}
    ls_gear_raw = (
        spec.get("low_speed_gear")
        or gears.get("low_speed_gear")
        or gears.get("gear_4")
        or {}
    )
    mn = float(ls_gear_raw.get("mn") or 3.0)
    z = int(ls_gear_raw.get("z") or 89)
    alpha = float(ls_gear_raw.get("alpha") or 20.0)
    beta = float(ls_gear_raw.get("beta_deg",ls_gear_raw.get("beta",12.0)))
    beta_rad = math.radians(beta)
    d = float(ls_gear_raw.get("d") or (mn * z / math.cos(beta_rad)))
    da = float(ls_gear_raw.get("da") or (d + 2.0 * mn))
    df = float(ls_gear_raw.get("df") or (d - 2.5 * mn))
    b = float(ls_gear_raw.get("b") or 75.0)
    bore_d = float(ls_gear_raw.get("bore_d") or (ls_segments[4]["diameter"] if len(ls_segments) > 4 else 68.0))
    hub_d = float(ls_gear_raw.get("hub_d") or max(bore_d * 1.6, 110.0))
    hub_l = float(ls_gear_raw.get("hub_l") or b)

    ls_gear = {
        "mn": round(mn, 3),
        "z": z,
        "alpha": round(alpha, 2),
        "beta": round(beta, 2),
        "d": round(d, 2),
        "da": round(da, 2),
        "df": round(df, 2),
        "b": round(b, 2),
        "bore_d": round(bore_d, 2),
        "hub_d": round(hub_d, 2),
        "hub_l": round(hub_l, 2),
        "material": str(ls_gear_raw.get("material") or raw.get("inputs",{}).get("gear_material") or "45钢 (调质)"),
    }

    # BOM
    default_bom = [
        {"item_no": 1, "part_no": "GBX-01", "name": "箱座", "qty": 1, "material": "HT200", "note": "铸造"},
        {"item_no": 2, "part_no": "GBX-02", "name": "箱盖", "qty": 1, "material": "HT200", "note": "铸造"},
        {"item_no": 3, "part_no": "GBX-03", "name": "高速轴(齿轮轴)", "qty": 1, "material": "40Cr", "note": "调质"},
        {"item_no": 4, "part_no": "GBX-04", "name": "中间轴", "qty": 1, "material": "45钢", "note": "调质"},
        {"item_no": 5, "part_no": "GBX-05", "name": "低速轴", "qty": 1, "material": "45钢", "note": "调质"},
        {"item_no": 6, "part_no": "GBX-06", "name": "高速级大齿轮", "qty": 1, "material": "45钢", "note": "调质"},
        {"item_no": 7, "part_no": "GBX-07", "name": "低速级小齿轮", "qty": 1, "material": "40Cr", "note": "调质"},
        {"item_no": 8, "part_no": "GBX-08", "name": "低速级大齿轮", "qty": 1, "material": "45钢", "note": "调质"},
        {"item_no": 9, "part_no": "GB/T 276", "name": "深沟球轴承", "qty": 6, "material": "GCr15", "note": "标准件"},
        {"item_no": 10, "part_no": "GB/T 1096", "name": "普通平键", "qty": 4, "material": "45钢", "note": "标准件"},
        {"item_no": 11, "part_no": "GB/T 5782", "name": "联接螺栓", "qty": housing["bolt_count"], "material": "8.8级", "note": "标准件"},
    ]
    bom = spec.get("bom") or default_bom
    if "hardware" in spec:
        from collections import Counter
        items=Counter(v["kind"] for v in spec["hardware"].values())
        rows=[("箱座与箱盖",2,housing_raw["material"]),("高速齿轮轴",1,raw["inputs"]["shaft_material"]),
              ("中间轴与输出轴",2,raw["inputs"]["shaft_material"]),("大齿轮",2,raw["inputs"]["gear_material"]),
              ("低速级小齿轮",1,raw["inputs"]["pinion_material"]),("轴承",6,"待核"),("端盖",6,"待核")]
        for kind,label in [("key","平键"),("sleeve","套筒"),("ring","定位环"),("bolt","M12 螺栓"),("washer","垫圈"),
                           ("nut","M12 螺母"),("pin","定位销"),("seal","密封环"),("plug","放油塞"),("vent","通气件")]:
            if items[kind]: rows.append((label,items[kind],"待核"))
        bom=[dict(item_no=i,part_no="ASM-%02d"%i,name=k,qty=n,material=m,note="试验") for i,(k,n,m) in enumerate(rows,1)]

    return {
        "project_name": str(raw.get("project_id") or spec.get("project_name") or "二级斜齿圆柱齿轮减速器"),
        "a1": a1,
        "a2": a2,
        "housing": housing,
        "low_speed_shaft": {
            "segments": ls_segments,
            "total_length": sum(s["length"] for s in ls_segments),
            "keyways": ls_keyways,
            "material": str(ls_shaft_raw.get("material") or "45钢 (调质)"),
        },
        "low_speed_gear": ls_gear,
        "bom": bom,
    }


def _create_gb_dxf() -> ezdxf.document.Drawing:
    """Create a new R2010 DXF document with GB/T layers and text/dim styles."""
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM

    for layer_name, props in CAD_LAYERS.items():
        if layer_name in doc.layers:
            layer = doc.layers.get(layer_name)
            layer.color = props["color"]
            layer.dxf.linetype = props["linetype"]
            layer.dxf.lineweight = props["lineweight"]
        else:
            doc.layers.add(
                layer_name,
                color=props["color"],
                linetype=props["linetype"],
                lineweight=props["lineweight"],
            )

    if "GB_TEXT" not in doc.styles:
        doc.styles.add("GB_TEXT", font="simhei.ttf")

    if "GB_DIM" not in doc.dimstyles:
        dimstyle = doc.dimstyles.new("GB_DIM")
        dimstyle.dxf.dimtxt = 5.0
        dimstyle.dxf.dimasz = 3.5
        dimstyle.dxf.dimexe = 2.0
        dimstyle.dxf.dimexo = 1.0
        dimstyle.dxf.dimgap = 1.5
        dimstyle.dxf.dimdec = 1
        dimstyle.dxf.dimclrd = 3
        dimstyle.dxf.dimclre = 3
        dimstyle.dxf.dimclrt = 3

    return doc


def _add_rect(
    msp: Any,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    layer: str = "OUTLINE",
) -> None:
    """Draw a closed axis-aligned rectangle."""
    msp.add_lwpolyline(
        [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
        close=True,
        dxfattribs={"layer": layer},
    )


def _add_centerline(msp: Any, p1: tuple[float, float], p2: tuple[float, float]) -> None:
    msp.add_line(p1, p2, dxfattribs={"layer": "CENTER"})


def _add_circle_centerlines(msp: Any, cx: float, cy: float, r: float, ext: float = 4.0) -> None:
    _add_centerline(msp, (cx - r - ext, cy), (cx + r + ext, cy))
    _add_centerline(msp, (cx, cy - r - ext), (cx, cy + r + ext))


def _add_text(
    msp: Any,
    text: str,
    pos: tuple[float, float],
    height: float = 4.5,
    layer: str = "TEXT",
    align: TextEntityAlignment = TextEntityAlignment.LEFT,
) -> None:
    entity = msp.add_text(
        text,
        height=height,
        dxfattribs={"layer": layer, "style": "GB_TEXT"},
    )
    entity.set_placement(pos, align=align)


def _add_linear_dim(
    msp: Any,
    p1: tuple[float, float],
    p2: tuple[float, float],
    distance: float,
    angle: float = 0.0,
    text_override: str | None = None,
) -> None:
    dim = msp.add_linear_dim(
        base=(
            (p1[0] + p2[0]) / 2.0 + (distance if angle == 90.0 else 0.0),
            (p1[1] + p2[1]) / 2.0 + (distance if angle == 0.0 else 0.0),
        ),
        p1=p1,
        p2=p2,
        angle=angle,
        text=text_override if text_override is not None else "<>",
        dimstyle="GB_DIM",
        dxfattribs={"layer": "DIM"},
    )
    dim.render()


def _draw_gb_frame_and_titleblock(
    msp: Any,
    sheet_w: float,
    sheet_h: float,
    drawing_no: str,
    title: str,
    scale_str: str,
    material: str,
) -> tuple[float, float]:
    """Draw GB/T 14689 drawing border and title block (标题栏) at bottom-right.

    Returns top-left (x, y) of the title block so BOM can stack above it.
    """
    # Outer trim border & inner drawing frame (10mm / 25mm binding margin)
    _add_rect(msp, 0.0, 0.0, sheet_w, sheet_h, layer="TITLEBLOCK")
    margin_l, margin_r, margin_b, margin_t = 25.0, 10.0, 10.0, 10.0
    ix0, iy0 = margin_l, margin_b
    ix1, iy1 = sheet_w - margin_r, sheet_h - margin_t
    _add_rect(msp, ix0, iy0, ix1, iy1, layer="TITLEBLOCK")

    # Standard GB/T 10609.1-2008 simplified title block: 180mm x 56mm at bottom-right
    tb_w, tb_h = 180.0, 56.0
    tx0 = ix1 - tb_w
    ty0 = iy0
    _add_rect(msp, tx0, ty0, ix1, ty0 + tb_h, layer="TITLEBLOCK")

    # Horizontal dividers
    for dy in (14.0, 28.0, 42.0):
        msp.add_line((tx0, ty0 + dy), (ix1, ty0 + dy), dxfattribs={"layer": "TITLEBLOCK"})

    # Vertical dividers
    msp.add_line((tx0 + 60.0, ty0), (tx0 + 60.0, ty0 + tb_h), dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_line((tx0 + 120.0, ty0), (tx0 + 120.0, ty0 + 42.0), dxfattribs={"layer": "TITLEBLOCK"})

    # Title block labels and values
    _add_text(msp, f"图名: {title}", (tx0 + 64.0, ty0 + 46.0), height=5.0, layer="TITLEBLOCK")
    _add_text(msp, f"图号: {drawing_no}", (tx0 + 4.0, ty0 + 46.0), height=4.2, layer="TITLEBLOCK")
    _add_text(msp, f"材料: {material}", (tx0 + 4.0, ty0 + 32.0), height=4.0, layer="TITLEBLOCK")
    _add_text(msp, f"比例: {scale_str}", (tx0 + 64.0, ty0 + 32.0), height=4.0, layer="TITLEBLOCK")
    _add_text(msp, "标准: GB/T 14689", (tx0 + 124.0, ty0 + 32.0), height=3.8, layer="TITLEBLOCK")
    _add_text(msp, "设计: AutoLab", (tx0 + 4.0, ty0 + 18.0), height=3.8, layer="TITLEBLOCK")
    _add_text(msp, "审核: [待人工审核]", (tx0 + 64.0, ty0 + 18.0), height=3.6, layer="TITLEBLOCK")
    _add_text(msp, "单位: mm", (tx0 + 124.0, ty0 + 18.0), height=3.8, layer="TITLEBLOCK")
    _add_text(msp, "AutoLab Studio 机械工程自动化平台", (tx0 + 64.0, ty0 + 4.5), height=3.8, layer="TITLEBLOCK")
    _add_text(msp, "第 1 张 / 共 1 张", (tx0 + 4.0, ty0 + 4.5), height=3.8, layer="TITLEBLOCK")

    return tx0, ty0 + tb_h


def _draw_bom_table(
    msp: Any,
    x_right: float,
    y_bottom: float,
    bom_items: list[dict[str, Any]],
) -> None:
    """Draw GB/T 10609.2 BOM table (明细栏) stacking upward above the title block."""
    col_widths = [14.0, 32.0, 56.0, 14.0, 32.0, 32.0]  # sum = 180mm
    headers = ["序号", "代号", "名称", "数量", "材料", "备注"]
    row_h = 8.0
    total_w = sum(col_widths)
    x0 = x_right - total_w

    total_rows = len(bom_items) + 1
    table_h = total_rows * row_h
    _add_rect(msp, x0, y_bottom, x_right, y_bottom + table_h, layer="TITLEBLOCK")

    # Vertical column lines
    cx = x0
    for w in col_widths[:-1]:
        cx += w
        msp.add_line((cx, y_bottom), (cx, y_bottom + table_h), dxfattribs={"layer": "TITLEBLOCK"})

    # Header row at bottom (GB/T 明细栏 builds upward from title block)
    msp.add_line((x0, y_bottom + row_h), (x_right, y_bottom + row_h), dxfattribs={"layer": "TITLEBLOCK"})
    cx = x0
    for header, w in zip(headers, col_widths):
        _add_text(msp, header, (cx + 2.0, y_bottom + 2.2), height=3.5, layer="TITLEBLOCK")
        cx += w

    # Item rows stacking upward
    for idx, item in enumerate(bom_items, start=1):
        ry = y_bottom + idx * row_h
        msp.add_line((x0, ry + row_h), (x_right, ry + row_h), dxfattribs={"layer": "TITLEBLOCK"})
        vals = [
            str(item.get("item_no", idx)),
            str(item.get("part_no", "")),
            str(item.get("name", "")),
            str(item.get("qty", 1)),
            str(item.get("material", "")),
            str(item.get("note", "")),
        ]
        cx = x0
        for val, w in zip(vals, col_widths):
            _add_text(msp, val, (cx + 2.0, ry + 2.2), height=3.2, layer="TEXT")
            cx += w


def _export_dxf_and_renders(
    doc: ezdxf.document.Drawing,
    out_dir: Path,
    stem: str,
) -> dict[str, str]:
    """Save .dxf and render .svg, .pdf, and .png via matplotlib backend."""
    _configure_matplotlib_chinese_fonts()
    out_dir.mkdir(parents=True, exist_ok=True)

    dxf_path = out_dir / f"{stem}.dxf"
    svg_path = out_dir / f"{stem}.svg"
    pdf_path = out_dir / f"{stem}.pdf"
    png_path = out_dir / f"{stem}.png"

    doc.saveas(str(dxf_path))

    fig = plt.figure(figsize=(11.69, 8.27), facecolor="white")
    ax = fig.add_axes([0.02, 0.02, 0.96, 0.96], facecolor="white")
    ctx = RenderContext(doc)
    cfg = Configuration(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.COLOR_SWAP_BW,
    )
    backend = MatplotlibBackend(ax)
    Frontend(ctx, backend, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    ax.set_aspect("equal")
    ax.axis("off")

    fig.savefig(str(svg_path), format="svg", bbox_inches="tight", facecolor="white")
    fig.savefig(str(pdf_path), format="pdf", bbox_inches="tight", facecolor="white")
    fig.savefig(str(png_path), format="png", dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    return {
        "dxf": str(dxf_path),
        "svg": str(svg_path),
        "pdf": str(pdf_path),
        "png": str(png_path),
    }


def generate_gearbox_assembly_drawing(spec: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Generate 1. gearbox_assembly_drawing (Front sectional, Top, Left views, a1/a2, BOM)."""
    doc = _create_gb_dxf()
    msp = doc.modelspace()

    sheet_w, sheet_h = 841.0, 594.0  # A1 landscape for assembly drawing
    tb_x0, tb_y_top = _draw_gb_frame_and_titleblock(
        msp, sheet_w, sheet_h,
        drawing_no="GBX-00",
        title="二级斜齿圆柱齿轮减速器装配图",
        scale_str="1:2",
        material="组合件",
    )
    _draw_bom_table(msp, sheet_w - 10.0, tb_y_top, spec["bom"])

    a1, a2 = spec["a1"], spec["a2"]
    housing = spec["housing"]
    L, W, H = housing["length"], housing["width"], housing["height"]
    scale = 0.5  # 1:2 drawing scale on A1 sheet

    # --- Front Sectional View (主视图 - 剖视) ---
    fx0, fy0 = 70.0, 310.0
    fL, fH = L * scale, H * scale
    _add_rect(msp, fx0, fy0, fx0 + fL, fy0 + fH, layer="OUTLINE")
    # Inner cavity
    wall = housing["wall_thickness"] * scale
    _add_rect(msp, fx0 + wall, fy0 + wall, fx0 + fL - wall, fy0 + fH - wall, layer="OUTLINE")
    # Section hatch on housing walls
    hatch = msp.add_hatch(color=8, dxfattribs={"layer": "HATCH"})
    hatch.paths.add_polyline_path([(fx0, fy0), (fx0 + fL, fy0), (fx0 + fL, fy0 + wall), (fx0, fy0 + wall)], is_closed=True)
    hatch.set_pattern_fill("ANSI31", scale=4.0)

    # Three shaft centerlines along X
    x_hs = fx0 + 65.0
    x_ms = x_hs + a1 * scale
    x_ls = x_ms + a2 * scale
    cy_shaft = fy0 + fH * 0.52
    _add_centerline(msp, (fx0 - 10.0, cy_shaft), (fx0 + fL + 10.0, cy_shaft))
    for xs, label, r_gear in ((x_hs, "I轴", 22.0), (x_ms, "II轴", 38.0), (x_ls, "III轴", 55.0)):
        _add_centerline(msp, (xs, fy0 - 8.0), (xs, fy0 + fH + 8.0))
        _add_rect(msp, xs - 12.0, cy_shaft - r_gear, xs + 12.0, cy_shaft + r_gear, layer="OUTLINE")
        _add_text(msp, label, (xs - 5.0, fy0 + fH + 10.0), height=4.5, layer="TEXT")

    _add_text(msp, "主视图 (全剖)", (fx0 + fL * 0.42, fy0 - 18.0), height=5.5, layer="TEXT")
    _add_linear_dim(msp, (x_hs, cy_shaft), (x_ms, cy_shaft), distance=-45.0, angle=0.0, text_override=f"a1={a1:.1f}")
    _add_linear_dim(msp, (x_ms, cy_shaft), (x_ls, cy_shaft), distance=-45.0, angle=0.0, text_override=f"a2={a2:.1f}")
    _add_linear_dim(msp, (fx0, fy0), (fx0 + fL, fy0), distance=-28.0, angle=0.0, text_override=f"L={L:.0f}")
    _add_linear_dim(msp, (fx0, fy0), (fx0, fy0 + fH), distance=-25.0, angle=90.0, text_override=f"H={H:.0f}")

    # --- Top View (俯视图) ---
    tx0, ty0 = fx0, 75.0
    fW = W * scale
    _add_rect(msp, tx0, ty0, tx0 + fL, ty0 + fW, layer="OUTLINE")
    _add_rect(msp, tx0 + wall, ty0 + wall, tx0 + fL - wall, ty0 + fW - wall, layer="HIDDEN")
    _add_centerline(msp, (tx0 - 10.0, ty0 + fW / 2.0), (tx0 + fL + 10.0, ty0 + fW / 2.0))
    for xs in (x_hs, x_ms, x_ls):
        _add_centerline(msp, (xs, ty0 - 8.0), (xs, ty0 + fW + 8.0))
    _add_linear_dim(msp, (tx0, ty0), (tx0, ty0 + fW), distance=-25.0, angle=90.0, text_override=f"B={W:.0f}")
    _add_text(msp, "俯视图", (tx0 + fL * 0.45, ty0 - 16.0), height=5.5, layer="TEXT")

    # --- Left View (左视图) ---
    lx0, ly0 = fx0 + fL + 55.0, fy0
    _add_rect(msp, lx0, ly0, lx0 + fW, ly0 + fH, layer="OUTLINE")
    _add_centerline(msp, (lx0 + fW / 2.0, ly0 - 8.0), (lx0 + fW / 2.0, ly0 + fH + 8.0))
    _add_centerline(msp, (lx0 - 8.0, cy_shaft), (lx0 + fW + 8.0, cy_shaft))
    msp.add_circle((lx0 + fW / 2.0, cy_shaft), radius=35.0, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((lx0 + fW / 2.0, cy_shaft), radius=24.0, dxfattribs={"layer": "HIDDEN"})
    _add_text(msp, "左视图", (lx0 + fW * 0.35, ly0 - 18.0), height=5.5, layer="TEXT")

    files = _export_dxf_and_renders(doc, out_dir, "gearbox_assembly_drawing")
    return {"name": "gearbox_assembly_drawing", "files": files, "a1": a1, "a2": a2}


def generate_low_speed_shaft_drawing(spec: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Generate 2. low_speed_shaft_drawing (stepped shaft, keyway detail, technical notes)."""
    doc = _create_gb_dxf()
    msp = doc.modelspace()

    sheet_w, sheet_h = 594.0, 420.0  # A2 landscape
    _draw_gb_frame_and_titleblock(
        msp, sheet_w, sheet_h,
        drawing_no="GBX-05",
        title="低速轴零件图",
        scale_str="1:1",
        material=spec["low_speed_shaft"]["material"],
    )

    shaft = spec["low_speed_shaft"]
    segments = shaft["segments"]
    total_len = shaft["total_length"]

    origin_x = 95.0
    cy = 245.0
    _add_centerline(msp, (origin_x - 15.0, cy), (origin_x + total_len + 15.0, cy))

    # Draw stepped shaft profile
    for seg in segments:
        x0 = origin_x + seg["x_start"]
        x1 = origin_x + seg["x_end"]
        r = seg["diameter"] / 2.0
        _add_rect(msp, x0, cy - r, x1, cy + r, layer="OUTLINE")
        # Segment length dimension above
        _add_linear_dim(
            msp,
            (x0, cy + r),
            (x1, cy + r),
            distance=16.0,
            angle=0.0,
            text_override=f"{seg['length']:.0f}",
        )
        # Diameter dimension below
        _add_linear_dim(
            msp,
            (x0 + seg["length"] * 0.5, cy - r),
            (x0 + seg["length"] * 0.5, cy + r),
            distance=-22.0,
            angle=90.0,
            text_override=f"Φ{seg['diameter']:.0f} [待人工审核]",
        )

    # Total length dimension
    _add_linear_dim(
        msp,
        (origin_x, cy + 40.0),
        (origin_x + total_len, cy + 40.0),
        distance=32.0,
        angle=0.0,
        text_override=f"总长 {total_len:.0f}",
    )

    # Keyways on main view + local cross-section detail (A-A)
    for kw in shaft["keyways"]:
        kx0 = origin_x + kw["x_start"]
        kx1 = kx0 + kw["length"]
        kh = kw["width"] * 0.5
        _add_rect(msp, kx0, cy - kh, kx1, cy + kh, layer="OUTLINE")

    # Local cross-section detail A-A
    if shaft["keyways"]:
        kw0 = shaft["keyways"][0]
        dx, dy = 150.0, 115.0
        dr = kw0.get("shaft_d", 45.0) * 0.6
        msp.add_circle((dx, dy), radius=dr, dxfattribs={"layer": "OUTLINE"})
        _add_circle_centerlines(msp, dx, dy, dr)
        kw_w = kw0["width"] * 0.6
        kw_d = kw0["depth"] * 0.6
        _add_rect(msp, dx - kw_w / 2.0, dy + dr - kw_d, dx + kw_w / 2.0, dy + dr, layer="OUTLINE")
        _add_text(msp, f"A-A 键槽局部放大 (b={kw0['width']:.0f}, t={kw0['depth']:.1f})", (dx - 35.0, dy - dr - 15.0), height=4.2, layer="TEXT")

    # Technical notes (技术要求)
    notes = [
        "技术要求:",
        "1. 材料: 45钢，调质处理，220~250 HBS。",
        "2. 未注圆角 R2，未注倒角 C1.5。",
        "3. 轴承配合轴颈公差与表面粗糙度: [待人工审核]。",
        "4. 键槽对称度公差按 GB/T 1095 执行: [待人工审核]。",
    ]
    for idx, line in enumerate(notes):
        _add_text(msp, line, (40.0, 120.0 - idx * 8.0), height=4.0, layer="TEXT")

    files = _export_dxf_and_renders(doc, out_dir, "low_speed_shaft_drawing")
    return {"name": "low_speed_shaft_drawing", "files": files, "total_length": total_len}


def generate_low_speed_gear_drawing(spec: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Generate 3. low_speed_gear_drawing (half-section front view, side view, parameter table)."""
    doc = _create_gb_dxf()
    msp = doc.modelspace()

    sheet_w, sheet_h = 594.0, 420.0  # A2 landscape
    gear = spec["low_speed_gear"]
    _draw_gb_frame_and_titleblock(
        msp, sheet_w, sheet_h,
        drawing_no="GBX-08",
        title="低速级大齿轮零件图",
        scale_str="1:2",
        material=gear["material"],
    )

    scale = 0.5
    ra = gear["da"] * 0.5 * scale
    rp = gear["d"] * 0.5 * scale
    rf = gear["df"] * 0.5 * scale
    rbore = gear["bore_d"] * 0.5 * scale
    rhub = gear["hub_d"] * 0.5 * scale
    bw = gear["b"] * scale

    # --- Half-section front view (半剖主视图) ---
    cx, cy = 170.0, 225.0
    _add_circle_centerlines(msp, cx, cy, ra, ext=8.0)
    msp.add_circle((cx, cy), radius=ra, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((cx, cy), radius=rp, dxfattribs={"layer": "CENTER"})
    msp.add_circle((cx, cy), radius=rf, dxfattribs={"layer": "HIDDEN"})
    msp.add_circle((cx, cy), radius=rhub, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((cx, cy), radius=rbore, dxfattribs={"layer": "OUTLINE"})
    _add_text(msp, "主视图", (cx - 10.0, cy - ra - 16.0), height=5.0, layer="TEXT")

    # --- Full-section side view (左视图 - 全剖) ---
    sx0 = cx + ra + 55.0
    sx1 = sx0 + bw
    _add_centerline(msp, (sx0 - 10.0, cy), (sx1 + 10.0, cy))
    _add_rect(msp, sx0, cy - ra, sx1, cy + ra, layer="OUTLINE")
    msp.add_line((sx0, cy + rp), (sx1, cy + rp), dxfattribs={"layer": "CENTER"})
    msp.add_line((sx0, cy - rp), (sx1, cy - rp), dxfattribs={"layer": "CENTER"})
    _add_rect(msp, sx0, cy - rbore, sx1, cy + rbore, layer="OUTLINE")
    # Hatch upper & lower web
    hatch = msp.add_hatch(color=8, dxfattribs={"layer": "HATCH"})
    hatch.paths.add_polyline_path([(sx0, cy + rbore), (sx1, cy + rbore), (sx1, cy + rf), (sx0, cy + rf)], is_closed=True)
    hatch.set_pattern_fill("ANSI31", scale=3.0)

    _add_linear_dim(msp, (sx0, cy + ra), (sx1, cy + ra), distance=18.0, angle=0.0, text_override=f"b={gear['b']:.1f}")
    _add_linear_dim(msp, (sx1, cy - ra), (sx1, cy + ra), distance=20.0, angle=90.0, text_override=f"da={gear['da']:.1f}")
    _add_linear_dim(msp, (sx0, cy - rbore), (sx0, cy + rbore), distance=-18.0, angle=90.0, text_override=f"Φ{gear['bore_d']:.0f}H7")
    _add_text(msp, "左视图 (全剖)", (sx0 + 2.0, cy - ra - 16.0), height=5.0, layer="TEXT")

    # --- Gear Parameter Table (齿轮参数表) ---
    tx, ty = 395.0, 385.0
    row_h, col1_w, col2_w = 10.0, 75.0, 75.0
    params = [
        ("模数 mn (mm)", f"{gear['mn']}"),
        ("齿数 z", f"{gear['z']}"),
        ("压力角 alpha (°)", f"{gear['alpha']}"),
        ("螺旋角 beta (°)", f"{gear['beta']}"),
        ("分度圆直径 d (mm)", f"{gear['d']}"),
        ("齿顶圆直径 da (mm)", f"{gear['da']}"),
        ("齿根圆直径 df (mm)", f"{gear['df']}"),
        ("齿宽 b (mm)", f"{gear['b']}"),
    ]
    _add_text(msp, "齿轮参数表", (tx + 40.0, ty + 6.0), height=5.0, layer="TEXT")
    for idx, (k, v) in enumerate(params):
        ry = ty - (idx + 1) * row_h
        _add_rect(msp, tx, ry, tx + col1_w, ry + row_h, layer="TITLEBLOCK")
        _add_rect(msp, tx + col1_w, ry, tx + col1_w + col2_w, ry + row_h, layer="TITLEBLOCK")
        _add_text(msp, k, (tx + 3.0, ry + 3.0), height=3.8, layer="TEXT")
        _add_text(msp, v, (tx + col1_w + 5.0, ry + 3.0), height=3.8, layer="TEXT")

    files = _export_dxf_and_renders(doc, out_dir, "low_speed_gear_drawing")
    return {"name": "low_speed_gear_drawing", "files": files, "gear": gear}


def generate_housing_base_drawing(spec: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Generate 4. housing_base_drawing (base views, bearing bore center distances, flange bolt pattern)."""
    doc = _create_gb_dxf()
    msp = doc.modelspace()

    sheet_w, sheet_h = 594.0, 420.0  # A2 landscape
    housing = spec["housing"]
    _draw_gb_frame_and_titleblock(
        msp, sheet_w, sheet_h,
        drawing_no="GBX-01",
        title="减速器箱座零件图",
        scale_str="1:2",
        material="HT200",
    )

    a1, a2 = spec["a1"], spec["a2"]
    L, W, H = housing["length"], housing["width"], housing["height"]
    scale = 0.5
    fL, fW, fH = L * scale, W * scale, (H * 0.55) * scale

    # --- Front View (主视图) ---
    fx0, fy0 = 60.0, 235.0
    _add_rect(msp, fx0, fy0, fx0 + fL, fy0 + fH, layer="OUTLINE")
    # Flange top lip
    fl_h = housing["flange_thickness"] * scale
    _add_rect(msp, fx0 - 8.0, fy0 + fH - fl_h, fx0 + fL + 8.0, fy0 + fH, layer="OUTLINE")
    # Bearing bores at split plane
    x_hs = fx0 + 45.0
    x_ms = x_hs + a1 * scale
    x_ls = x_ms + a2 * scale
    for bx, bd in (
        (x_hs, housing["bearing_bore_hs"]),
        (x_ms, housing["bearing_bore_ms"]),
        (x_ls, housing["bearing_bore_ls"]),
    ):
        r = bd * 0.5 * scale
        _add_circle_centerlines(msp, bx, fy0 + fH, r)
        msp.add_arc((bx, fy0 + fH), radius=r, start_angle=180, end_angle=360, dxfattribs={"layer": "OUTLINE"})

    _add_linear_dim(msp, (x_hs, fy0 + fH), (x_ms, fy0 + fH), distance=24.0, angle=0.0, text_override=f"a1={a1:.1f}")
    _add_linear_dim(msp, (x_ms, fy0 + fH), (x_ls, fy0 + fH), distance=24.0, angle=0.0, text_override=f"a2={a2:.1f}")
    _add_text(msp, "箱座主视图", (fx0 + fL * 0.4, fy0 - 15.0), height=5.0, layer="TEXT")

    # --- Top View (俯视图 - 含凸缘螺栓孔分布) ---
    tx0, ty0 = fx0, 75.0
    _add_rect(msp, tx0, ty0, tx0 + fL, ty0 + fW, layer="OUTLINE")
    wall = housing["wall_thickness"] * scale
    _add_rect(msp, tx0 + wall, ty0 + wall, tx0 + fL - wall, ty0 + fW - wall, layer="OUTLINE")
    _add_centerline(msp, (tx0 - 8.0, ty0 + fW / 2.0), (tx0 + fL + 8.0, ty0 + fW / 2.0))

    # Flange bolt pattern
    bolt_n = max(4, housing["bolt_count"])
    bolt_r = housing["bolt_diameter"] * 0.5 * scale
    half_n = max(2, bolt_n // 2)
    for i in range(half_n):
        bx = tx0 + 18.0 + i * ((fL - 36.0) / max(1, half_n - 1))
        if housing.get("feet"):
            bx=tx0+(housing["feet"][2*i][0]-housing["left_edge"])*scale
        for by in ((ty0+38*scale,ty0+fW-38*scale) if housing.get("feet") else (ty0 + 5.0, ty0 + fW - 5.0)):
            msp.add_circle((bx, by), radius=bolt_r, dxfattribs={"layer": "OUTLINE"})
            _add_circle_centerlines(msp, bx, by, bolt_r, ext=2.0)

    _add_linear_dim(msp, (tx0, ty0), (tx0 + fL, ty0), distance=-18.0, angle=0.0, text_override=f"L={L:.0f}")
    _add_linear_dim(msp, (tx0, ty0), (tx0, ty0 + fW), distance=-18.0, angle=90.0, text_override=f"W={W:.0f}")
    _add_text(msp, f"俯视图 ({bolt_n}-Φ{housing['bolt_diameter']:.0f} 螺栓孔)", (tx0 + fL * 0.28, ty0 - 28.0), height=4.8, layer="TEXT")

    files = _export_dxf_and_renders(doc, out_dir, "housing_base_drawing")
    return {"name": "housing_base_drawing", "files": files, "a1": a1, "a2": a2}


def build_drawing_review_checklist(spec: dict[str, Any]) -> dict[str, Any]:
    """Generate drawing_review_checklist.json marking tolerances, ISO fits, and surface roughness."""
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_name": spec["project_name"],
        "status": "PENDING_HUMAN_REVIEW",
        "items": [
            {
                "drawing": "gearbox_assembly_drawing",
                "category": "center_distance_tolerance",
                "target": f"中心距 a1={spec['a1']} mm, a2={spec['a2']} mm",
                "proposed_spec": "±fa (按 GB/T 10095.1)",
                "review_status": "[待人工审核]",
            },
            {
                "drawing": "gearbox_assembly_drawing",
                "category": "iso_fit",
                "target": "轴承内圈与轴颈配合",
                "proposed_spec": "H7/k6",
                "review_status": "[待人工审核]",
            },
            {
                "drawing": "gearbox_assembly_drawing",
                "category": "iso_fit",
                "target": "轴承外圈与箱体轴承孔配合",
                "proposed_spec": "H7/js6",
                "review_status": "[待人工审核]",
            },
            {
                "drawing": "low_speed_shaft_drawing",
                "category": "surface_roughness",
                "target": "轴承配合轴颈及齿轮安装段",
                "proposed_spec": "Ra 1.6 μm (过渡圆角 Ra 3.2 μm)",
                "review_status": "[待人工审核]",
            },
            {
                "drawing": "low_speed_gear_drawing",
                "category": "iso_fit_and_roughness",
                "target": f"齿轮内孔 Φ{spec['low_speed_gear']['bore_d']} 与齿面",
                "proposed_spec": "内孔 H7/k6, 齿面 Ra 1.6 μm",
                "review_status": "[待人工审核]",
            },
            {
                "drawing": "housing_base_drawing",
                "category": "surface_roughness_and_tolerance",
                "target": "剖分面及轴承座孔",
                "proposed_spec": "剖分面 Ra 3.2 μm, 轴承孔 H7 / Ra 1.6 μm",
                "review_status": "[待人工审核]",
            },
        ],
    }


def generate_all_gearbox_drawings(
    engineering_data: dict[str, Any] | Any,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Generate all 4 GB/T 2D CAD drawings (.dxf/.svg/.pdf/.png) and review checklist."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = extract_gearbox_spec(engineering_data)

    drawings = {
        "gearbox_assembly_drawing": generate_gearbox_assembly_drawing(spec, out_dir),
        "low_speed_shaft_drawing": generate_low_speed_shaft_drawing(spec, out_dir),
        "low_speed_gear_drawing": generate_low_speed_gear_drawing(spec, out_dir),
        "housing_base_drawing": generate_housing_base_drawing(spec, out_dir),
    }

    checklist = build_drawing_review_checklist(spec)
    checklist_path = out_dir / "drawing_review_checklist.json"
    checklist_path.write_text(json.dumps(checklist, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "spec": spec,
        "drawings": drawings,
        "checklist_path": str(checklist_path),
        "output_dir": str(out_dir),
    }
