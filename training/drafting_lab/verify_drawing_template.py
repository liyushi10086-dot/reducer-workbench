"""Oracle verifier for GB-compliant native .dwg drawings against CADMoBan TEMPLATE_SPEC.json."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import ezdxf

if __package__:
    from .autocad_paths import find_accore
else:
    from autocad_paths import find_accore

SPEC_PATH = Path(__file__).resolve().parents[1] / "templates" / "TEMPLATE_SPEC.json"
ACCORE = find_accore()


def _boxes_overlap(a: dict[str, float], b: dict[str, float], min_gap: float = 0.0) -> bool:
    return not (
        a["xmax"] + min_gap <= b["xmin"]
        or b["xmax"] + min_gap <= a["xmin"]
        or a["ymax"] + min_gap <= b["ymin"]
        or b["ymax"] + min_gap <= a["ymin"]
    )


def _gdt_count(msp) -> int:
    """Count native tolerances or intact, editable three-cell Stage 5C frames."""
    count = len(msp.query("TOLERANCE"))
    for ref in msp.query("INSERT"):
        if not ref.dxf.name.startswith("GB_GDT_"):
            continue
        block = ref.block()
        if block is None:
            continue
        values = {e.dxf.text for e in block.query("TEXT")}
        border = any(p.closed and len(p) == 4 for p in block.query("LWPOLYLINE"))
        symbol = len(block.query("CIRCLE")) == 2 or (block.query("SOLID") and len(block.query("LINE")) >= 3)
        if border and symbol and len(block.query("LINE")) >= 2 and "A" in values and any("0." in v for v in values):
            count += 1
    return count


def verify_dwg(
    *,
    dwg_path: Path,
    template_name: str,
    work_dir: Path,
    expect_bom: bool = False,
    expected_3d_extent_mm: float | None = None,
    placed_scale: float | None = None,
    view_bboxes: dict[str, dict[str, float]] | None = None,
    min_view_gap_mm: float = 10.0,
    require_section_hatch: bool = False,
    require_gdt: bool = False,
) -> dict[str, Any]:
    spec_data = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    tpl = next(t for t in spec_data["templates"] if t["filename"] == template_name)
    allowed_layers = {l["name"] for l in tpl["layers"]}
    allowed_styles = {s["name"] for s in tpl["text_styles"]}
    allowed_dims = {d["name"] for d in tpl["dim_styles"]}

    msp_tpl = next(l for l in tpl["layouts"] if l["name"] == "Model")
    sheet_w = float(msp_tpl["bbox"]["width"])
    sheet_h = float(msp_tpl["bbox"]["height"])

    # Convert DWG back to DXF independently via accoreconsole
    work_dir.mkdir(parents=True, exist_ok=True)
    ascii_dwg = work_dir / "verify_in.dwg"
    ascii_dxf = work_dir / "verify_out.dxf"
    scr_path = work_dir / "verify.scr"
    if ascii_dxf.exists():
        ascii_dxf.unlink()
    shutil.copy2(dwg_path, ascii_dwg)
    scr_path.write_text(f'_.DXFOUT\n"{ascii_dxf}"\n16\n_.QUIT\n_Y\n', encoding="ascii")
    proc = subprocess.run(
        [str(ACCORE), "/i", str(ascii_dwg), "/s", str(scr_path), "/l", "en-US"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0 or not ascii_dxf.exists():
        return {"dwg": str(dwg_path), "status": "FAIL", "failed_checks": ["dwg_readback_failed"]}

    doc = ezdxf.readfile(str(ascii_dxf))
    fails: list[str] = []

    aud = doc.audit()
    if aud.errors:
        fails.append(f"ezdxf_audit_errors:{len(aud.errors)}")

    msp = doc.modelspace()
    hatches = [e for e in msp.query("HATCH") if e.dxf.layer == "剖面符号"]
    gdt_count = _gdt_count(msp)
    if require_section_hatch and not hatches:
        fails.append("missing_section_hatch")
    if require_gdt and not gdt_count:
        fails.append("missing_gdt")
    bad_layers = sorted({e.dxf.layer for e in msp if e.dxf.layer not in allowed_layers})
    if bad_layers:
        fails.append(f"illegal_layers:{bad_layers}")

    bad_styles = sorted({e.dxf.style for e in msp.query("TEXT MTEXT") if e.dxf.style not in allowed_styles})
    if bad_styles:
        fails.append(f"illegal_text_styles:{bad_styles}")

    bad_dims = sorted({e.dxf.dimstyle for e in msp.query("DIMENSION") if e.dxf.dimstyle not in allowed_dims})
    if bad_dims:
        fails.append(f"illegal_dim_styles:{bad_dims}")

    # Ensure dimension overrides/texts do not contain European decimal comma
    for d in msp.query("DIMENSION"):
        txt = str(d.dxf.get("text", ""))
        if "," in txt and not txt.startswith("\\"):
            fails.append(f"dim_comma_text:{txt}")
    if "GB" in doc.dimstyles:
        dsep = doc.dimstyles.get("GB").dxf.get("dimdsep", 46)
        if dsep == 44:
            fails.append("dimstyle_GB_comma_decimal")

    # Check title block
    tb_inserts = [e for e in msp.query("INSERT") if e.dxf.name == "标题栏填写"]
    tb_zone: dict[str, float] | None = None
    if not tb_inserts:
        fails.append("missing_titleblock_insert")
    else:
        tb_x = float(tb_inserts[0].dxf.insert.x)
        tb_y = float(tb_inserts[0].dxf.insert.y)
        tb_zone = {"xmin": tb_x, "ymin": tb_y, "xmax": tb_x + 180.0, "ymax": tb_y + 56.0}
        atts = {a.dxf.tag: a.dxf.text.strip() for a in tb_inserts[0].attribs}
        for req in ("设计", "材料", "比例", "名称", "图号"):
            if not atts.get(req):
                fails.append(f"empty_title_attr:{req}")
        if atts.get("设计") == "张三" or atts.get("名称") == "底座":
            fails.append("unreplaced_placeholder_in_titleblock")

    # Check BOM if assembly
    bom_rows = [e for e in msp.query("INSERT") if e.dxf.name == "明细表"]
    bom_hdr = [e for e in msp.query("INSERT") if e.dxf.name == "明细表头"]
    if expect_bom:
        if not bom_hdr:
            fails.append("missing_bom_header")
        if len(bom_rows) < 5:
            fails.append(f"insufficient_bom_rows:{len(bom_rows)}")
        if tb_zone is not None:
            tb_zone["ymax"] = tb_zone["ymax"] + 8.0 * (len(bom_rows) + 1)

    # Check geometry containment inside sheet bounds
    geom_cnt = 0
    xs, ys = [], []
    for e in msp:
        if e.dxf.layer == "粗实线" and e.dxftype() in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE", "SPLINE", "ELLIPSE"):
            geom_cnt += 1
            if e.dxftype() == "LINE":
                xs.extend([e.dxf.start.x, e.dxf.end.x])
                ys.extend([e.dxf.start.y, e.dxf.end.y])
            elif e.dxftype() in ("CIRCLE", "ARC"):
                xs.extend([e.dxf.center.x - e.dxf.radius, e.dxf.center.x + e.dxf.radius])
                ys.extend([e.dxf.center.y - e.dxf.radius, e.dxf.center.y + e.dxf.radius])
    if geom_cnt < 5:
        fails.append(f"too_few_view_entities:{geom_cnt}")
    if xs and ys:
        if min(xs) < 0.0 or max(xs) > sheet_w or min(ys) < 0.0 or max(ys) > sheet_h:
            fails.append("geometry_outside_sheet")
        if expected_3d_extent_mm is not None and placed_scale is not None:
            if view_bboxes and "main" in view_bboxes:
                mb = view_bboxes["main"]
                main_max = max(mb["width"], mb["height"]) / placed_scale
                if abs(main_max - expected_3d_extent_mm) > 2.5:
                    fails.append(f"main_view_3d_2d_mismatch:{main_max:.2f}_vs_{expected_3d_extent_mm:.2f}")
            else:
                w_2d = (max(xs) - min(xs)) / placed_scale
                h_2d = (max(ys) - min(ys)) / placed_scale
                max_2d = max(w_2d, h_2d)
                if max_2d + 1.0 < expected_3d_extent_mm or max_2d > 2.5 * expected_3d_extent_mm + 50.0:
                    fails.append(f"3d_2d_extent_mismatch:{w_2d:.2f}x{h_2d:.2f}_vs_{expected_3d_extent_mm:.2f}")

    # Check multi-view separation & non-overlap with titleblock/BOM
    if view_bboxes:
        names = list(view_bboxes.keys())
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                if _boxes_overlap(view_bboxes[names[i]], view_bboxes[names[j]], min_gap=min_view_gap_mm):
                    fails.append(f"view_overlap_or_too_close:{names[i]}_{names[j]}")
            if tb_zone is not None and _boxes_overlap(view_bboxes[names[i]], tb_zone, min_gap=2.0):
                fails.append(f"view_overlaps_titleblock_bom:{names[i]}")

    return {
        "dwg": str(dwg_path),
        "template": template_name,
        "status": "PASS" if not fails else "FAIL",
        "failed_checks": fails,
        "view_entities_on_thick_layer": geom_cnt,
        "bom_rows": len(bom_rows),
        "dim_count": len(list(msp.query("DIMENSION"))),
        "section_hatch_count": len(hatches),
        "gdt_count": gdt_count,
    }
