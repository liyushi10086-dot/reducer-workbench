"""Stage 5C drawings. Core: 3 sheets. Full: 13 with individual caps, 9 for legacy cases."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import ezdxf

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB))

from dwg_pdf_export import export_dwg_to_pdf  # noqa: E402
from export_nx_views import export_nx_views  # noqa: E402
from gb_layout_engine import select_standard_scale  # noqa: E402
import gb_section_composer as gb  # noqa: E402
from reducer_part_composers import (  # noqa: E402
    compose_endcap,
    compose_support_cap,
    compose_housing_base,
    compose_housing_cover,
    compose_shaft,
)
from verify_drawing_template import verify_dwg  # noqa: E402

CORE_SHEETS = ["shaft_I", "gear_4", "assembly"]
FULL_SHEETS = [
    "shaft_I",
    "shaft_II",
    "shaft_III",
    "gear_4",
    "endcap_through",
    "endcap_blind",
    "housing_base",
    "housing_cover",
    "assembly",
]


def _read(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _resolve_sheets(raw: str) -> list[str]:
    key = raw.strip().lower()
    if key == "core":
        return list(CORE_SHEETS)
    if key == "full":
        return list(FULL_SHEETS)
    alias = {"shaft": "shaft_I", "disk": "gear_4"}
    out = [alias.get(tok.strip(), tok.strip()) for tok in raw.split(",") if tok.strip()]
    unknown = [s for s in out if s not in FULL_SHEETS]
    if unknown:
        raise ValueError(f"Unknown sheet names: {unknown}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--sheets", default="core", help="core | full | comma-separated sheet keys")
    args = ap.parse_args()

    case = Path(args.case_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    work = out_dir / "_work_5c"
    out_dir.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    os.environ.update(TMP=str(work), TEMP=str(work), MPLCONFIGDIR=str(work / "mpl"))

    cad = _read(case / "cad" / "gearbox_cad_spec.json")
    eng = _read(case / "engineering.json")
    bom = _read(case / "bom.json")
    sheets = _resolve_sheets(args.sheets)

    # Map sheet key -> (prt_stem_or_None, nx_view_map, template, output_dwg_name)
    job_defs = {
        "shaft_I": ("high_speed_shaft", {"main": "Right", "side": "Top"}, "A3_新.dwt", f"{args.prefix}_输入轴_5C.dwg"),
        "shaft_II": ("intermediate_shaft", {"main": "Right"}, "A3_新.dwt", f"{args.prefix}_中间轴_5C.dwg"),
        "shaft_III": ("low_speed_shaft", {"main": "Right"}, "A3_新.dwt", f"{args.prefix}_输出轴_5C.dwg"),
        "gear_4": ("gear_z4", {"main": "Top"}, "A2_新.dwt", f"{args.prefix}_低速大齿轮_5C.dwg"),
        "endcap_through": (None, {}, "A3_新.dwt", f"{args.prefix}_透盖_5C.dwg"),
        "endcap_blind": (None, {}, "A3_新.dwt", f"{args.prefix}_闷盖_5C.dwg"),
        "housing_base": ("housing_base", {"main": "Top", "top": "Front", "side": "Right"}, "A1_新.dwt", f"{args.prefix}_箱座_5C.dwg"),
        "housing_cover": ("housing_cover", {"main": "Top", "top": "Front", "side": "Right"}, "A1_新.dwt", f"{args.prefix}_箱盖_5C.dwg"),
        "assembly": ("gearbox_assembly", {"top": "TopSplitSection", "main": "Front", "side": "Right"}, "A1_新.dwt", f"{args.prefix}_二级减速器装配图_5C.dwg"),
    }

    caps = {}
    if cad["housing"].get("support_design"):
        expanded = []
        for tag in sheets:
            if tag not in ("endcap_through", "endcap_blind"):
                expanded.append(tag)
                continue
            for seat in cad["housing"]["support_design"]["supports"]:
                for end in seat["ends"]:
                    if end["through"] != (tag == "endcap_through"):
                        continue
                    name = tag + "_" + end["code"]
                    caps[name] = (seat, end)
                    stem, views, tpl, filename = job_defs[tag]
                    job_defs[name] = (stem, views, tpl, filename.replace("_5C.", "_"+end["code"]+"_5C."))
                    expanded.append(name)
        sheets = expanded
    rows = []
    for tag in sheets:
        stem, vmap, tpl, dwg_name = job_defs[tag]
        local = work / tag
        local.mkdir(exist_ok=True)
        views = {}
        if stem is not None:
            for src in (case / "cad").glob("*.prt" if tag == "assembly" else stem + ".prt"):
                shutil.copyfile(src, local / src.name)
            for role, vname in vmap.items():
                views[role] = export_nx_views(local / f"{stem}.prt", local, role, vname, True, journal=LAB / "nx_section_views.py")

        dwg_path = out_dir / dwg_name
        env = cad["housing"]["envelope"]
        w_mm, d_mm, h_mm = float(env["L_mm"]), float(env["W_mm"]), float(env["H_mm"])

        if tag == "assembly":
            # Use projected shaft span, not just housing width. Reserve leader rails
            # between the technical table, main elevation and side elevation.
            depth = views["side"]["bbox"]["width"]
            height = views["main"]["bbox"]["height"]
            scale = next((k for k in (.5,.4,.2) if (w_mm+depth)*k <= 407
                          and depth*k <= 205 and height*k <= 154), None)
            if scale is None:
                raise ValueError("A1 usable assembly area insufficient")
            s = gb.Sheet(tpl, local, views, scale)
            comp = gb.assembly(s, cad, dwg_path, case, eng, bom, prefix=args.prefix)
            extent = w_mm
        elif tag.startswith("shaft_"):
            l_mm = float(cad["shafts"][tag]["total_length_mm"])
            scale = 1.0 if l_mm <= 280.0 else (0.5 if l_mm <= 520.0 else 0.4)
            s = gb.Sheet(tpl, local, views, scale)
            comp = gb.shaft(s, cad, dwg_path, eng=eng, prefix=args.prefix) if tag == "shaft_I" else compose_shaft(s, cad, tag, dwg_path, eng=eng, prefix=args.prefix)
            extent = l_mm
        elif tag == "gear_4":
            da_mm = float(cad["gears"]["gear_4"]["da"])
            scale = 1.0 if da_mm <= 220.0 else (0.5 if da_mm <= 440.0 else 0.4)
            s = gb.Sheet(tpl, local, views, scale)
            comp = gb.gear(s, cad, dwg_path, eng=eng, prefix=args.prefix)
            extent = da_mm
        elif tag in caps:
            seat, end = caps[tag]
            s = gb.Sheet(tpl, local, views, 1.0 if seat["boss_od"] <= 120 else .5)
            comp = compose_support_cap(s, cad, seat, end, dwg_path, args.prefix)
            extent = None
        elif tag.startswith("endcap_"):
            kind = "through" if tag == "endcap_through" else "blind"
            skey = "shaft_I" if kind == "through" else "shaft_II"
            d_sp = float(cad["bearings"][skey][0]["D"])
            scale = 1.0 if d_sp <= 90.0 else 0.5
            s = gb.Sheet(tpl, local, views, scale)
            comp = compose_endcap(s, cad, kind, skey, dwg_path, eng=eng, prefix=args.prefix)
            extent = None
        else:
            is_cover = (tag == "housing_cover")
            hm = float(cad["housing"]["cover_height"] if is_cover else cad["housing"]["base_height"])
            scale = select_standard_scale([(w_mm, hm), (d_mm, hm), (w_mm, d_mm)], 560.0, 420.0, arrangement="L_grid")
            s = gb.Sheet(tpl, local, views, scale)
            comp = compose_housing_cover(s, cad, dwg_path, eng, args.prefix) if is_cover else compose_housing_base(s, cad, dwg_path, eng, args.prefix)
            extent = w_mm

        ver = verify_dwg(
            dwg_path=dwg_path,
            template_name=tpl,
            work_dir=local / "verify",
            expect_bom=(tag == "assembly"),
            expected_3d_extent_mm=extent,
            placed_scale=s.scale,
            view_bboxes=s.boxes,
            require_section_hatch=tag not in ("housing_base", "housing_cover"),
            require_gdt=tag in ("shaft_I", "shaft_II", "shaft_III", "gear_4", "housing_base"),
        )
        readback = local / "verify" / "verify_out.dxf"
        if readback.exists():
            gb.preview(ezdxf.readfile(readback), dwg_path.with_suffix(".png"), comp["sheet_mm"])
        pdf_res = export_dwg_to_pdf(
            dwg_path,
            dwg_path.with_suffix(".pdf"),
            tpl,
            local / "pdf",
            fallback_dxf=readback if readback.exists() else None,
        )
        rows.append({"name": dwg_name, "sheet_key": tag, "compose": comp, "verify": ver, "pdf": pdf_res})

    summary = {
        "total": len(rows),
        "passed": sum(1 for r in rows if r["verify"]["status"] == "PASS" and r["pdf"].get("ok")),
        "failed": sum(1 for r in rows if r["verify"]["status"] != "PASS" or not r["pdf"].get("ok")),
    }
    (out_dir / "stage5c_audit.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("STAGE 5C PACK:", summary)
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
