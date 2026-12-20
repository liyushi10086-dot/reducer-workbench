"""Stage 15.5: Independent 8-Domain Mechanical Drafting Auditor (zero production imports)."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import bbox as ezbbox
import pymupdf as fitz


def _find_repo_root() -> Path:
    env_root = os.environ.get("AUTOLAB_ROOT")
    candidates = ([Path(env_root).expanduser()] if env_root else []) + [
        Path(__file__).resolve().parents[3],
        Path(__file__).resolve().parents[2],
        Path.home() / ".gemini" / "antigravity" / "scratch" / "AutoLabStudio",
    ]
    for root in candidates:
        if (root / "training" / "templates" / "TEMPLATE_SPEC.json").is_file():
            return root.resolve()
    return Path(__file__).resolve().parents[3]


REPO_ROOT = _find_repo_root()
SPEC_PATH = REPO_ROOT / "training" / "templates" / "TEMPLATE_SPEC.json"
_ACCORE_PATHS = (
    ([Path(os.environ["AUTOLAB_ACCORE"]).expanduser()] if os.environ.get("AUTOLAB_ACCORE") else [])
    + [
        Path(r"C:\Program Files\Autodesk\AutoCAD 2018\accoreconsole.exe"),
        Path(r"E:\CAD2018\AutoCAD 2018\accoreconsole.exe"),
    ]
)
ACCORE_EXE = next((p for p in _ACCORE_PATHS if p.is_file()), _ACCORE_PATHS[0])

DOMAIN_WEIGHTS: dict[str, float] = {
    "DA1_dimensioning": 15.0,
    "DA2_views_scale_bounds": 12.0,
    "DA3_sectioning_rules": 12.0,
    "DA4_tolerances_fits": 15.0,
    "DA5_surface_roughness": 10.0,
    "DA6_balloons_bom": 14.0,
    "DA7_3d_2d_deliverables": 12.0,
    "DA8_manufacturability_readability": 10.0,
}

STANDARD_SCALES: list[float] = [2.0, 1.0, 2.0 / 3.0, 0.5, 0.4, 0.25, 0.2, 0.15, 0.1]
DEPRECATED_GB_PATTERNS: tuple[str, ...] = (
    r"GB/T\s*1182-2008",
    r"GB/T\s*1800\.1-2009",
    r"GB/T\s*1800\.2-2009",
    r"GB/T\s*3077-1999",
    r"GB/T\s*131-1993",
)


class _DraftingRecorder:
    def __init__(self) -> None:
        self.domain_checks: dict[str, list[bool]] = {k: [] for k in DOMAIN_WEIGHTS}
        self.findings: list[dict[str, Any]] = []

    def check(
        self,
        domain: str,
        check_id: str,
        passed: bool,
        *,
        severity: str = "critical",
        message: str = "",
        evidence: Any = None,
    ) -> None:
        self.domain_checks[domain].append(bool(passed))
        if not passed:
            self.findings.append({
                "domain": domain,
                "check_id": check_id,
                "severity": severity,
                "message": message,
                "evidence": evidence,
            })


def _boxes_overlap(a: dict[str, float], b: dict[str, float], min_gap: float = 0.0) -> bool:
    return not (
        a["xmax"] + min_gap <= b["xmin"]
        or b["xmax"] + min_gap <= a["xmin"]
        or a["ymax"] + min_gap <= b["ymin"]
        or b["ymax"] + min_gap <= a["ymin"]
    )


def _seg_intersect(a1: tuple[float, float], a2: tuple[float, float], b1: tuple[float, float], b2: tuple[float, float]) -> bool:
    def ccw(p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]) -> bool:
        return (p3[1] - p1[1]) * (p2[0] - p1[0]) > (p2[1] - p1[1]) * (p3[0] - p1[0])

    if min(
        math.hypot(a1[0] - b1[0], a1[1] - b1[1]),
        math.hypot(a1[0] - b2[0], a1[1] - b2[1]),
        math.hypot(a2[0] - b1[0], a2[1] - b1[1]),
        math.hypot(a2[0] - b2[0], a2[1] - b2[1]),
    ) < 1e-3:
        return False
    return ccw(a1, b1, b2) != ccw(a2, b1, b2) and ccw(a1, a2, b1) != ccw(a1, a2, b2)


def _gdt_count(msp) -> int:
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


def _verify_pdf(pdf_path: Path, sheet_w: float, sheet_h: float) -> tuple[bool, dict[str, Any]]:
    if not pdf_path.is_file() or pdf_path.stat().st_size < 5000:
        return False, {"reason": "missing_or_small", "bytes": pdf_path.stat().st_size if pdf_path.is_file() else 0}
    try:
        with fitz.open(str(pdf_path)) as doc:
            if len(doc) != 1:
                return False, {"reason": f"pages={len(doc)}"}
            page = doc[0]
            rect = page.rect
            draw_cnt = len(page.get_drawings())
            w_mm = rect.width * 25.4 / 72.0
            h_mm = rect.height * 25.4 / 72.0
            ratio_ok = abs((rect.width / max(1e-6, rect.height)) - (sheet_w / max(1e-6, sheet_h))) <= 0.1
            size_ok = abs(w_mm - sheet_w) <= 3.0 and abs(h_mm - sheet_h) <= 3.0
            ok = draw_cnt >= 40 and ratio_ok and size_ok
            return ok, {
                "pages": len(doc),
                "vector_drawings": draw_cnt,
                "width_mm": round(w_mm, 2),
                "height_mm": round(h_mm, 2),
                "ratio_ok": ratio_ok,
                "size_ok": size_ok,
                "bytes": pdf_path.stat().st_size,
            }
    except Exception as exc:
        return False, {"reason": str(exc)}


def _extract_balloon_numbers_and_leaders(msp) -> tuple[list[int], list[tuple[tuple[float, float], tuple[float, float]]]]:
    balloon_circles = [
        e for e in msp.query("CIRCLE")
        if e.dxf.layer == "细实线" and 4.0 <= float(e.dxf.radius) <= 6.0
    ]
    note_texts = [e for e in msp.query("TEXT") if e.dxf.layer == "文字及注释"]
    nums: list[int] = []
    for c in balloon_circles:
        cx, cy = float(c.dxf.center.x), float(c.dxf.center.y)
        r = float(c.dxf.radius)
        best_num: int | None = None
        best_dist = 1e9
        for t in note_texts:
            txt = t.dxf.text.strip()
            if not txt.isdigit():
                continue
            pos = t.get_placement()[1]
            if pos is None:
                continue
            d = math.hypot(float(pos.x) - cx, float(pos.y) - cy)
            if d <= r + 1.0 and d < best_dist:
                best_dist = d
                best_num = int(txt)
        if best_num is not None:
            nums.append(best_num)

    thin_lines = [
        ((float(e.dxf.start.x), float(e.dxf.start.y)), (float(e.dxf.end.x), float(e.dxf.end.y)))
        for e in msp.query("LINE")
        if e.dxf.layer == "细实线"
    ]
    leaders: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for c in balloon_circles:
        cx, cy = float(c.dxf.center.x), float(c.dxf.center.y)
        r = float(c.dxf.radius)
        for p0, p1 in thin_lines:
            d0 = abs(math.hypot(p0[0] - cx, p0[1] - cy) - r)
            d1 = abs(math.hypot(p1[0] - cx, p1[1] - cy) - r)
            if d0 < 0.35 or d1 < 0.35:
                leaders.append((p0, p1))
    return nums, leaders


def audit_drawing_sheet(
    *,
    dwg_path: Path,
    dxf_path: Path,
    pdf_path: Path,
    png_path: Path,
    sheet_key: str,
    cad_spec: dict[str, Any],
    eng_data: dict[str, Any],
    bom_data: list[dict[str, Any]] | None = None,
    view_bboxes: dict[str, dict[str, float]] | None = None,
    placed_scale: float | None = None,
    template_name: str | None = None,
    checklist_path: Path | None = None,
) -> dict[str, Any]:
    """Audit a single GB engineering drawing across all 8 engineering & readability domains."""
    rec = _DraftingRecorder()
    tpl_default = {
        "assembly": "A1_新.dwt",
        "housing_base": "A1_新.dwt",
        "housing_cover": "A1_新.dwt",
        "gear_4": "A2_新.dwt",
    }.get(sheet_key, "A3_新.dwt")
    tpl_name = template_name or tpl_default

    spec_data = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    tpl = next(t for t in spec_data["templates"] if t["filename"] == tpl_name)
    allowed_layers = {l["name"] for l in tpl["layers"]}
    allowed_styles = {s["name"] for s in tpl["text_styles"]}
    allowed_dims = {d["name"] for d in tpl["dim_styles"]}
    msp_tpl = next(l for l in tpl["layouts"] if l["name"] == "Model")
    sheet_w = float(msp_tpl["bbox"]["width"])
    sheet_h = float(msp_tpl["bbox"]["height"])

    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    texts = [e.dxf.text for e in msp.query("TEXT")]
    all_txt = "\n".join(texts)
    dims = list(msp.query("DIMENSION"))
    dim_texts = [str(d.dxf.get("text", "")) for d in dims]
    dim_rendered_vals = []
    for d in dims:
        t = str(d.dxf.get("text", ""))
        if t and t != "<>":
            dim_rendered_vals.append(t)
        else:
            try:
                m_val = d.get_measurement()
                dim_rendered_vals.append(f"{m_val:g}")
            except Exception:
                dim_rendered_vals.append("")
    all_dim_txt = "\n".join(dim_texts + dim_rendered_vals)

    # =========================================================================
    # DA1: Dimensioning & Dimension Chains (15 pts)
    # =========================================================================
    da1 = "DA1_dimensioning"
    support_code = None
    if sheet_key.startswith(("endcap_through_EC-", "endcap_blind_EC-")):
        sheet_key, support_code = sheet_key.rsplit("_",1)
    min_dims = {"assembly": 4, "gear_4": 7, "endcap_through": 6, "endcap_blind": 4}.get(sheet_key, 5)
    rec.check(da1, "DA1_min_dim_count", len(dims) >= min_dims,
              message=f"Dimension count {len(dims)} < {min_dims}")

    comma_dims = [t for t in dim_texts if "," in t and not t.startswith("\\")]
    dsep = doc.dimstyles.get("GB").dxf.get("dimdsep", 46) if "GB" in doc.dimstyles else 46
    rec.check(da1, "DA1_no_dim_comma", not comma_dims and dsep != 44,
              message=f"European decimal comma found: {comma_dims}")

    # No meaningless 4-decimal explicit overrides on sheet
    four_dec_hits = re.findall(r"(?:φ|a\d?\s*=\s*)?\d+\.\d{4}\b", "\n".join(dim_texts))
    rec.check(da1, "DA1_no_4dec_dimension", len(four_dec_hits) == 0,
              message=f"Excessive 4-decimal dimension precision: {four_dec_hits}")

    if sheet_key.startswith("shaft_"):
        has_ref_dim = any("(" in t and ")" in t and "0/" not in t for t in dim_texts)
        rec.check(da1, "DA1_open_axial_chain", has_ref_dim,
                  message="Shaft axial dimension chain lacks reference (...) segment -> closed chain risk")
        has_key_depth_tol = bool(re.search(r"\(\s*0\s*/\s*-0\.\d+\s*\)", all_dim_txt))
        rec.check(da1, "DA1_shaft_keyway_depth_tol", has_key_depth_tol,
                  message="Shaft keyway depth d-t1 missing negative limit deviation (0/-0.2)")

    if sheet_key == "gear_4":
        has_hub_key_tol = bool(re.search(r"\(\s*\+0\.\d+\s*/\s*0\s*\)", all_dim_txt))
        rec.check(da1, "DA1_gear_keyway_depth_tol", has_hub_key_tol,
                  message="Gear keyway depth d+t2 missing positive limit deviation (+0.2/0)")
        if cad_spec.get("gears", {}).get("gear_4", {}).get("web_spec"):
            wt = float(cad_spec["gears"]["gear_4"]["web_spec"]["web_thickness"])
            sc_factor = float(placed_scale or 1.0)
            has_wt = any(
                abs(float(m) - wt) < 0.25 or abs(float(m) / sc_factor - wt) < 0.25
                for m in re.findall(r"\b\d+(?:\.\d+)?\b", all_dim_txt)
            )
            rec.check(da1, "DA1_web_thickness_dim", has_wt,
                      message=f"Webbed gear missing web thickness dimension {wt} mm")

    if sheet_key in ("assembly", "gear_4", "housing_base", "housing_cover", "shaft_I"):
        has_cd_tol = bool(re.search(r"±\s*0\.\d{2,3}", all_txt + "\n" + all_dim_txt))
        rec.check(da1, "DA1_center_distance_tolerance", has_cd_tol,
                  message="Missing center-distance limit deviation (±fa per GB/T 10095.1)")

    # =========================================================================
    # DA2: Views, Scale & Sheet Bounds (12 pts)
    # =========================================================================
    da2 = "DA2_views_scale_bounds"
    if placed_scale is not None:
        sc_ok = any(abs(placed_scale - s) < 1e-4 for s in STANDARD_SCALES)
        rec.check(da2, "DA2_standard_scale", sc_ok, message=f"Non-standard scale {placed_scale}")

    xs, ys = [], []
    for e in msp:
        if e.dxf.layer == "粗实线" and e.dxftype() in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE", "SPLINE", "ELLIPSE"):
            if e.dxftype() == "LINE":
                xs.extend([e.dxf.start.x, e.dxf.end.x])
                ys.extend([e.dxf.start.y, e.dxf.end.y])
            elif e.dxftype() in ("CIRCLE", "ARC"):
                xs.extend([e.dxf.center.x - e.dxf.radius, e.dxf.center.x + e.dxf.radius])
                ys.extend([e.dxf.center.y - e.dxf.radius, e.dxf.center.y + e.dxf.radius])
    bounds_ok = bool(xs and ys) and min(xs) >= 0.0 and max(xs) <= sheet_w and min(ys) >= 0.0 and max(ys) <= sheet_h
    rec.check(da2, "DA2_geometry_inside_sheet", bounds_ok,
              message="Thick-layer geometry missing or outside sheet bounds")

    if view_bboxes:
        req_views = {
            "assembly": {"main", "top", "side"},
            "shaft_I": {"main", "side"},
            "gear_4": {"main", "side"},
            "endcap_through": {"main", "side", "detail"},
            "endcap_blind": {"main", "side"},
            "housing_base": {"main", "top", "side"},
            "housing_cover": {"main", "top", "side"},
        }.get(sheet_key, {"main"})
        rec.check(da2, "DA2_required_views_present", req_views.issubset(view_bboxes.keys()),
                  message=f"Missing required views: {sorted(req_views - set(view_bboxes.keys()))}")

        tb_ins = [e for e in msp.query("INSERT") if e.dxf.name == "标题栏填写"]
        bom_rows = [e for e in msp.query("INSERT") if e.dxf.name == "明细表"]
        tb_zone = None
        if tb_ins:
            tx, ty = float(tb_ins[0].dxf.insert.x), float(tb_ins[0].dxf.insert.y)
            tb_zone = {"xmin": tx, "ymin": ty, "xmax": tx + 180.0, "ymax": ty + 56.0 + (8.0 * (len(bom_rows) + 1) if bom_rows else 0.0)}
        vnames = list(view_bboxes.keys())
        v_ov = any(_boxes_overlap(view_bboxes[vnames[i]], view_bboxes[vnames[j]], min_gap=8.0)
                   for i in range(len(vnames)) for j in range(i + 1, len(vnames)))
        tb_ov = bool(tb_zone and any(_boxes_overlap(view_bboxes[vn], tb_zone, min_gap=1.0) for vn in vnames))
        rec.check(da2, "DA2_views_non_overlapping", not v_ov and not tb_ov,
                  message=f"View overlap={v_ov}, titleblock/BOM overlap={tb_ov}")

    bad_layers = sorted({e.dxf.layer for e in msp if e.dxf.layer not in allowed_layers})
    bad_styles = sorted({e.dxf.style for e in msp.query("TEXT MTEXT") if e.dxf.style not in allowed_styles})
    bad_dims = sorted({e.dxf.dimstyle for e in dims if e.dxf.dimstyle not in allowed_dims})
    rec.check(da2, "DA2_template_layers_styles_valid", not bad_layers and not bad_styles and not bad_dims,
              message=f"Illegal layers={bad_layers}, styles={bad_styles}, dimstyles={bad_dims}")

    # =========================================================================
    # DA3: Sectioning Rules & Hatching (12 pts)
    # =========================================================================
    da3 = "DA3_sectioning_rules"
    if support_code:
        design = cad_spec["housing"]["support_design"]
        matches = [(seat,end) for seat in design["supports"] for end in seat["ends"]
                   if end["code"] == support_code and end["through"] == (sheet_key=="endcap_through")]
        ok = len(matches) == 1 and bool(view_bboxes and "side" in view_bboxes and placed_scale)
        if ok:
            seat, end = matches[0]
            box = view_bboxes["side"]
            cx,cy = (box["xmin"]+box["xmax"])/2,(box["ymin"]+box["ymax"])/2
            radius = design["fastener"]["hole_d"]*placed_scale/2
            holes = [(e.dxf.center.x,e.dxf.center.y) for e in msp.query("CIRCLE")
                     if abs(e.dxf.radius-radius)<.01 and box["xmin"]<e.dxf.center.x<box["xmax"]
                     and box["ymin"]<e.dxf.center.y<box["ymax"]]
            ok = len(holes)==len(seat["holes"]) and all(
                any(abs(x-cx-dx*placed_scale)<.02 and abs(y-cy-dy*placed_scale)<.02 for x,y in holes)
                for dx,dy in seat["holes"])
        rec.check(da3, "DA3_matching_cap_pattern", ok,
                  message="Cap identity or hole pattern differs from bearing support design")
    hatches = list(msp.query("HATCH"))
    sec_hatches = [h for h in hatches if h.dxf.layer == "剖面符号"]
    wrong_layer_hatches = [h for h in hatches if h.dxf.layer != "剖面符号"]
    min_h = {"assembly": 6, "shaft_I": 1, "shaft_II": 2, "shaft_III": 2, "gear_4": 2, "endcap_through": 3, "endcap_blind": 2}.get(sheet_key, 0)
    if min_h > 0:
        rec.check(da3, "DA3_required_section_hatches", len(sec_hatches) >= min_h,
                  message=f"Section hatch count {len(sec_hatches)} < {min_h}")
    rec.check(da3, "DA3_hatch_layer_and_pattern",
              len(wrong_layer_hatches) == 0 and all(h.dxf.pattern_name in ("ANSI31", "SOLID") for h in sec_hatches),
              message="Hatch placed on illegal layer or wrong pattern")

    if sheet_key == "assembly":
        wavy_cnt = sum(1 for e in msp if e.dxf.layer == "波浪线")
        for view in ("main", "side", "top"):
            box = (view_bboxes or {}).get(view)
            count = 0
            if box:
                for hatch in sec_hatches:
                    bounds = ezbbox.extents([hatch])
                    if not bounds.has_data:
                        continue
                    if (bounds.extmin.x >= box["xmin"]-.1 and bounds.extmax.x <= box["xmax"]+.1
                        and bounds.extmin.y >= box["ymin"]-.1 and bounds.extmax.y <= box["ymax"]+.1):
                        count += 1
            rec.check(da3, f"DA3_material_in_{view}", count > 0,
                      message=f"No material section inside {view} view")
        # Reject the old pair of open four-vertex rectangles on the wave layer.
        fake = [e for e in msp.query("LWPOLYLINE") if e.dxf.layer == "波浪线"
                and len(e) == 4 and len({round(p[0],4) for p in e}) == 2
                and len({round(p[1],4) for p in e}) == 2]
        rec.check(da3, "DA3_no_rectangular_breakout", not fake,
                  message="Rectangular placeholder used as local section boundary")
        rec.check(da3, "DA3_assembly_local_broken_section", wavy_cnt >= 2,
                  message=f"Assembly main view missing local broken-out section 波浪线 ({wavy_cnt})")
    if sheet_key.startswith("shaft_") or sheet_key == "gear_4":
        rec.check(da3, "DA3_section_callout_present", "A-A" in all_txt,
                  message="Missing A-A section label")

    # =========================================================================
    # DA4: Tolerances & Fits Validity (15 pts)
    # =========================================================================
    da4 = "DA4_tolerances_fits"
    bearing_lines = [ln for ln in all_txt.splitlines() if "轴承" in ln]
    bad_brg_fit = any("H7/k6" in ln or "H7/js6" in ln for ln in bearing_lines)
    if checklist_path and checklist_path.is_file():
        try:
            chk_doc = json.loads(checklist_path.read_text(encoding="utf-8"))
            for it in chk_doc.get("items", []):
                if "轴承" in str(it.get("target", "")) and ("H7/k6" in str(it.get("proposed_spec", "")) or "H7/js6" in str(it.get("proposed_spec", ""))):
                    bad_brg_fit = True
        except Exception:
            pass
    rec.check(da4, "DA4_no_bearing_bilateral_fit", not bad_brg_fit,
              message="Rolling bearing fit illegally specified as bilateral H7/k6 or H7/js6")

    if sheet_key == "assembly":
        rec.check(da4, "DA4_gear_shaft_bilateral_fit", "H7/k6" in all_txt or "H7/r6" in all_txt,
                  message="Assembly missing gear-to-shaft bilateral fit H7/k6 or H7/r6")
        rec.check(da4, "DA4_endcap_fit_valid", "H7/f9" in all_txt or "H7/d11" in all_txt,
                  message="Assembly missing endcap clearance fit H7/f9 or H7/d11")
    elif sheet_key.startswith("shaft_"):
        rec.check(da4, "DA4_shaft_keyway_n9", "N9" in all_dim_txt, message="Shaft keyway missing N9 tolerance")
    elif sheet_key == "gear_4":
        rec.check(da4, "DA4_gear_keyway_js9", "JS9" in all_dim_txt, message="Gear keyway missing JS9 tolerance")
        rec.check(da4, "DA4_gear_bore_h7", "H7" in all_dim_txt, message="Gear bore missing H7 tolerance")
    elif sheet_key.startswith("endcap_"):
        rec.check(da4, "DA4_endcap_spigot_f7", "f7" in all_dim_txt or "f9" in all_dim_txt,
                  message="Endcap spigot missing f7/f9 tolerance")
    elif sheet_key == "housing_base":
        rec.check(da4, "DA4_housing_bore_h7", "H7" in all_txt, message="Housing base missing H7 bearing bore tolerance")

    if sheet_key.startswith("shaft_") or sheet_key in ("gear_4", "housing_base"):
        gdt_n = _gdt_count(msp)
        datum_n = sum(1 for e in msp.query("INSERT") if e.dxf.name == "基准")
        rec.check(da4, "DA4_gdt_and_datum_present", gdt_n >= 1 and datum_n >= 1,
                  message=f"Missing GDT ({gdt_n}) or datum ({datum_n}) block")

    # =========================================================================
    # DA5: Surface Roughness Completeness (10 pts)
    # =========================================================================
    da5 = "DA5_surface_roughness"
    rough_ins = [e for e in msp.query("INSERT") if e.dxf.name == "粗糙度"]
    ccd_vals = [
        next((a.dxf.text.strip() for a in ins.attribs if a.dxf.tag == "CCD"), "")
        for ins in rough_ins
    ]
    if sheet_key != "assembly":
        has_gen_ra = ("其余" in all_txt) and any(re.fullmatch(r"\d+(?:\.\d+)?", v) and float(v) >= 6.3 for v in ccd_vals)
        rec.check(da5, "DA5_general_roughness_with_value", has_gen_ra,
                  message=f"Missing upper-right '其余 Ra' with numeric value (ccd_vals={ccd_vals})")
    if sheet_key.startswith("shaft_") or sheet_key in ("gear_4", "housing_base"):
        rec.check(da5, "DA5_functional_ra_1_6", any(v in ("0.8", "1.6") for v in ccd_vals),
                  message=f"Missing precision functional surface Ra 0.8/1.6 (ccd_vals={ccd_vals})")
    elif sheet_key.startswith("endcap_") or sheet_key == "housing_cover":
        rec.check(da5, "DA5_mating_ra_3_2", "3.2" in ccd_vals,
                  message=f"Missing mating face Ra 3.2 (ccd_vals={ccd_vals})")

    # =========================================================================
    # DA6: Assembly Balloons, Leaders & BOM (14 pts)
    # =========================================================================
    da6 = "DA6_balloons_bom"
    if sheet_key == "assembly":
        bom_hdr = [e for e in msp.query("INSERT") if e.dxf.name == "明细表头"]
        bom_rows = [e for e in msp.query("INSERT") if e.dxf.name == "明细表"]
        bom_seqs: list[int] = []
        bom_codes: set[str] = set()
        for ins in bom_rows:
            atts = {a.dxf.tag: a.dxf.text.strip() for a in ins.attribs}
            if atts.get("序号", "").isdigit():
                bom_seqs.append(int(atts["序号"]))
            if atts.get("代号"):
                bom_codes.add(atts["代号"])
        seq_ok = bool(bom_hdr) and len(bom_rows) >= 10 and sorted(bom_seqs) == list(range(1, len(bom_rows) + 1))
        rec.check(da6, "DA6_bom_table_complete_sequential", seq_ok,
                  message=f"BOM header/rows invalid: rows={len(bom_rows)}, seqs={sorted(bom_seqs)[:5]}")

        b_nums, leaders = _extract_balloon_numbers_and_leaders(msp)
        missing_b = sorted(set(bom_seqs) - set(b_nums))
        extra_b = sorted(set(b_nums) - set(bom_seqs))
        rec.check(da6, "DA6_bom_balloon_100pct_coverage", not missing_b and not extra_b and len(b_nums) == len(bom_seqs),
                  message=f"Balloon coverage mismatch: missing={missing_b}, extra={extra_b}",
                  evidence={"bom_count": len(bom_seqs), "balloon_count": len(b_nums)})

        crossings = sum(
            1 for i in range(len(leaders)) for j in range(i + 1, len(leaders))
            if _seg_intersect(*leaders[i], *leaders[j])
        )
        rec.check(da6, "DA6_balloon_leaders_zero_crossings", crossings == 0,
                  message=f"Balloon leader crossings={crossings} > 0")

        mods = eng_data.get("modules", {})
        m01_mot = str(mods.get("M01_motor_selection", {}).get("summary", {}).get("motor", {}).get("model", ""))
        m14_sel = mods.get("M14_bearing_selection", {}).get("summary", {}).get("selected", {})
        exp_codes = {str(m14_sel.get(k, {}).get("designation", "")) for k in ("shaft_I", "shaft_II", "shaft_III")}
        rec.check(da6, "DA6_motor_in_scope", not m01_mot or m01_mot not in bom_codes
                  or "motor" in cad_spec.get("expected_solids", {}),
                  message="Motor listed but absent from reducer assembly")
        exp_codes.discard("")
        rec.check(da6, "DA6_bom_matches_engineering", exp_codes.issubset(bom_codes),
                  message=f"BOM missing expected eng codes: {sorted(exp_codes - bom_codes)}")
    else:
        rec.check(da6, "DA6_part_has_no_bom", len([e for e in msp.query("INSERT") if e.dxf.name == "明细表"]) == 0,
                  message="Part drawing unexpectedly contains assembly BOM rows")

    # =========================================================================
    # DA7: 3D Model, Calculation & 3-Piece Deliverables Consistency (12 pts)
    # =========================================================================
    da7 = "DA7_3d_2d_deliverables"
    files_ok = dwg_path.is_file() and pdf_path.is_file() and png_path.is_file() and dwg_path.stat().st_size > 1000 and png_path.stat().st_size > 1000
    rec.check(da7, "DA7_three_piece_files_exist", files_ok, message="Missing DWG, PDF, or PNG deliverable")

    pdf_ok, pdf_info = _verify_pdf(pdf_path, sheet_w, sheet_h)
    rec.check(da7, "DA7_vector_pdf_valid", pdf_ok, message=f"Vector PDF invalid: {pdf_info}")

    exp_3d_map = {
        "assembly": float(cad_spec.get("housing", {}).get("envelope", {}).get("L_mm", 0.0)),
        "housing_base": float(cad_spec.get("housing", {}).get("envelope", {}).get("L_mm", 0.0)),
        "housing_cover": float(cad_spec.get("housing", {}).get("envelope", {}).get("L_mm", 0.0)),
        "gear_4": float(cad_spec.get("gears", {}).get("gear_4", {}).get("da", 0.0)),
        "shaft_I": float(cad_spec.get("shafts", {}).get("shaft_I", {}).get("total_length_mm", 0.0)),
        "shaft_II": float(cad_spec.get("shafts", {}).get("shaft_II", {}).get("total_length_mm", 0.0)),
        "shaft_III": float(cad_spec.get("shafts", {}).get("shaft_III", {}).get("total_length_mm", 0.0)),
    }
    if sheet_key in exp_3d_map and view_bboxes and "main" in view_bboxes and placed_scale:
        main_ext = max(view_bboxes["main"]["width"], view_bboxes["main"]["height"]) / placed_scale
        rec.check(da7, "DA7_3d_2d_extent_match", abs(main_ext - exp_3d_map[sheet_key]) <= 2.5,
                  message=f"2D main extent {main_ext:.2f} != 3D {exp_3d_map[sheet_key]:.2f}")

    if sheet_key in ("shaft_I", "gear_4"):
        gk = "gear_1" if sheet_key == "shaft_I" else "gear_4"
        g_spec = cad_spec.get("gears", {}).get(gk, {})
        rec.check(da7, "DA7_gear_table_matches_eng",
                  str(g_spec.get("z", "")) in all_txt and f"{g_spec.get('mn', ''):g}" in all_txt,
                  message=f"Gear parameter table disagrees with {gk} z/mn")

    if checklist_path and checklist_path.is_file():
        chk_st = json.loads(checklist_path.read_text(encoding="utf-8")).get("status")
        rec.check(da7, "DA7_no_pending_checklist", chk_st != "PENDING_HUMAN_REVIEW",
                  message=f"Legacy checklist still PENDING_HUMAN_REVIEW: {checklist_path}")

    # =========================================================================
    # DA8: Manufacturability, Assembly Guidance & Readability (10 pts)
    # =========================================================================
    da8 = "DA8_manufacturability_readability"
    tb_ins = [e for e in msp.query("INSERT") if e.dxf.name == "标题栏填写"]
    tb_ok = False
    if tb_ins:
        atts = {a.dxf.tag: a.dxf.text.strip() for a in tb_ins[0].attribs}
        tb_ok = all(atts.get(k) for k in ("设计", "材料", "比例", "名称", "图号")) and atts.get("设计") != "张三" and atts.get("名称") != "底座"
    rec.check(da8, "DA8_titleblock_valid", tb_ok, message="Titleblock missing required attributes or contains placeholder")

    notes_ok = True
    if sheet_key.startswith("shaft_"):
        notes_ok = ("HBW" in all_txt or "HRC" in all_txt) and "GB/T 145-2001" in all_txt and "GB/T 1804" in all_txt
    elif sheet_key == "gear_4":
        notes_ok = ("HBW" in all_txt or "HRC" in all_txt) and "GB/T 1804" in all_txt
    elif sheet_key.startswith("endcap_"):
        notes_ok = "铸件" in all_txt and "GB/T 1804" in all_txt
    elif sheet_key == "housing_base":
        notes_ok = "时效" in all_txt and "GB/T 1804" in all_txt
    elif sheet_key == "housing_cover":
        notes_ok = ("配作" in all_txt or "配镗" in all_txt) and "时效" in all_txt
    elif sheet_key == "assembly":
        notes_ok = "试车" in all_txt and "温升" in all_txt
    rec.check(da8, "DA8_required_process_notes", notes_ok, message=f"Missing required process/assembly notes for {sheet_key}")

    dep_hits = [pat for pat in DEPRECATED_GB_PATTERNS if re.search(pat, all_txt)]
    rec.check(da8, "DA8_no_deprecated_gb_codes", len(dep_hits) == 0,
              message=f"Deprecated GB standard codes cited: {dep_hits}")

    # Check severe text overlap clusters on note/text layer using lightweight estimated text bounding boxes
    t_boxes: list[tuple[float, float, float, float]] = []
    for e in msp.query("TEXT"):
        if e.dxf.layer != "文字及注释":
            continue
        txt = str(e.dxf.text or "")
        if not txt.strip():
            continue
        align, p1, p2 = e.get_placement()
        pos = p2 if (p2 is not None and align.name != "LEFT") else p1
        if pos is None:
            continue
        px, py = float(pos.x), float(pos.y)
        h = float(e.dxf.get("height", 3.5))
        w = max(2.0, sum(0.75 if ord(c) > 127 else 0.48 for c in txt) * h)
        aname = align.name
        if "CENTER" in aname or "MIDDLE" in aname:
            x0, x1 = px - w / 2.0, px + w / 2.0
        elif "RIGHT" in aname:
            x0, x1 = px - w, px
        else:
            x0, x1 = px, px + w
        if "MIDDLE" in aname:
            y0, y1 = py - h / 2.0, py + h / 2.0
        elif "TOP" in aname:
            y0, y1 = py - h, py
        else:
            y0, y1 = py, py + h
        t_boxes.append((x0, y0, x1, y1))
    ov_pairs = 0
    for i in range(len(t_boxes)):
        ax0, ay0, ax1, ay1 = t_boxes[i]
        for j in range(i + 1, len(t_boxes)):
            bx0, by0, bx1, by1 = t_boxes[j]
            if min(ax1, bx1) - max(ax0, bx0) > 1.0 and min(ay1, by1) - max(ay0, by0) > 0.8:
                ov_pairs += 1
    max_ov = 4 if sheet_key == "assembly" else 2
    rec.check(da8, "DA8_no_excessive_text_collisions", ov_pairs <= max_ov,
              message=f"Excessive text overlap pairs={ov_pairs} > {max_ov}")

    # =========================================================================
    # Scoring & Hard Zero-Tolerance Veto
    # =========================================================================
    domain_scores: dict[str, dict[str, Any]] = {}
    raw_total = 0.0
    for dom, weight in DOMAIN_WEIGHTS.items():
        checks = rec.domain_checks[dom]
        ratio = (sum(1 for c in checks if c) / len(checks)) if checks else 1.0
        pts = round(weight * ratio, 2)
        raw_total += pts
        domain_scores[dom] = {"weight": weight, "checks_total": len(checks), "checks_passed": sum(1 for c in checks if c), "score": pts}

    crit_cnt = sum(1 for f in rec.findings if f["severity"] == "critical")
    raw_total = round(raw_total, 2)
    final_score = min(raw_total, 59.0) if crit_cnt > 0 else raw_total
    passed = (crit_cnt == 0) and (final_score >= 95.0)
    return {
        "auditor": "mechanical-design-auditor-drafting",
        "version": "15.5.0",
        "sheet_key": sheet_key,
        "dwg": str(dwg_path),
        "verdict": "PASS" if passed else "FAIL",
        "passed": passed,
        "total_score": final_score,
        "raw_score": raw_total,
        "critical_error_count": crit_cnt,
        "domain_scores": domain_scores,
        "findings": rec.findings,
    }


def _dxfout_via_accore(dwg_path: Path, out_dxf: Path) -> bool:
    if not ACCORE_EXE.is_file() or not dwg_path.is_file():
        return False
    out_dxf.parent.mkdir(parents=True, exist_ok=True)
    scr_path = out_dxf.with_suffix(".scr")
    scr_path.write_text(
        f'._DXFOUT\n"{out_dxf.as_posix()}"\n16\n._QUIT\n_Y\n',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [str(ACCORE_EXE), "/i", str(dwg_path), "/s", str(scr_path)],
        capture_output=True,
        text=True,
        encoding="gbk",
        errors="replace",
        timeout=120,
    )
    return out_dxf.is_file() and out_dxf.stat().st_size > 1000 and proc.returncode == 0


def audit_drawing_pack(case_dir: Path, drawings_5c_dir: Path, *, rerun_dwg: bool = False) -> dict[str, Any]:
    """Audit all sheets listed in drawings_5c/stage5c_audit.json."""
    case_dir = Path(case_dir).resolve()
    d5c = Path(drawings_5c_dir).resolve()
    audit_5c = json.loads((d5c / "stage5c_audit.json").read_text(encoding="utf-8"))
    cad_spec = json.loads((case_dir / "cad" / "gearbox_cad_spec.json").read_text(encoding="utf-8"))
    eng_data = json.loads((case_dir / "engineering.json").read_text(encoding="utf-8"))
    bom_data = json.loads((case_dir / "bom.json").read_text(encoding="utf-8"))
    chk_p = (case_dir / "drawings" / "drawing_review_checklist.json") if d5c.parent == case_dir else None

    sheet_results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="aud_dxf_") as td:
        td_path = Path(td)
        for row in audit_5c.get("rows", []):
            sk = row.get("sheet_key", "")
            if not sk:
                nm = row["name"]
                sk = "assembly" if "装配图" in nm else ("gear_4" if "齿轮" in nm else "shaft_I")
            comp = row["compose"]
            dwg_p = d5c / row["name"]
            dxf_p = d5c / "_work_5c" / sk / "verify" / "verify_out.dxf"
            if not dxf_p.is_file():
                old_tag = {"shaft_I": "shaft", "gear_4": "disk"}.get(sk, sk)
                dxf_p = d5c / "_work_5c" / old_tag / "verify" / "verify_out.dxf"
            if rerun_dwg or not dxf_p.is_file():
                tmp_dxf = td_path / f"{sk}.dxf"
                if _dxfout_via_accore(dwg_p, tmp_dxf):
                    dxf_p = tmp_dxf
            res = audit_drawing_sheet(
                dwg_path=dwg_p,
                dxf_path=dxf_p,
                pdf_path=dwg_p.with_suffix(".pdf"),
                png_path=dwg_p.with_suffix(".png"),
                sheet_key=sk,
                cad_spec=cad_spec,
                eng_data=eng_data,
                bom_data=bom_data,
                view_bboxes=comp.get("view_bboxes"),
                placed_scale=comp.get("scale"),
                template_name=comp.get("template"),
                checklist_path=chk_p if (chk_p is not None and chk_p.is_file()) else None,
            )
            sheet_results.append(res)

    passed_all = all(r["passed"] for r in sheet_results)
    avg_score = round(sum(r["total_score"] for r in sheet_results) / max(1, len(sheet_results)), 2)
    min_score = min((r["total_score"] for r in sheet_results), default=0.0)
    return {
        "passed": passed_all,
        "sheets_total": len(sheet_results),
        "sheets_passed": sum(1 for r in sheet_results if r["passed"]),
        "avg_score": avg_score,
        "min_score": min_score,
        "results": sheet_results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent 8-Domain Mechanical Drafting Auditor")
    parser.add_argument("--case-dir", required=True, help="Case delivery directory containing engineering.json, bom.json, cad/")
    parser.add_argument("--drawings-dir", default="", help="5C drawings directory (defaults to <case-dir>/drawings_5c)")
    parser.add_argument("--rerun-dwg", action="store_true", help="Independently DXFOUT .dwg files via AutoCAD accoreconsole.exe")
    parser.add_argument("--out", default="", help="Optional JSON output path")
    args = parser.parse_args()

    cdir = Path(args.case_dir).resolve()
    d5c = Path(args.drawings_dir).resolve() if args.drawings_dir else (cdir / "drawings_5c")
    report = audit_drawing_pack(cdir, d5c, rerun_dwg=args.rerun_dwg)
    txt = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(txt, encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
