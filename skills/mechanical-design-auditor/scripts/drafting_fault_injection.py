"""Stage 15.5: 108-scenario drafting fault injection & clean false-positive rate benchmark (zero production imports)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

import ezdxf
import pymupdf as fitz

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from drafting_auditor import _find_repo_root, audit_drawing_pack, audit_drawing_sheet  # noqa: E402

REPO_ROOT = _find_repo_root()
CLEAN_ROOT = REPO_ROOT / "training" / "drafting_academy" / "auditor_eval" / "clean_packs"
OUT_JSON = REPO_ROOT / "training" / "drafting_academy" / "stage15_5_fault_injection_results.json"


def _load_clean_contexts() -> list[dict[str, Any]]:
    cases = [
        ("EXAM-RC3-B1-02", REPO_ROOT / "training" / "graduation_exam" / "batch1_rc3_out" / "EXAM-RC3-B1-02" / "delivery" / "EXAM-RC3-B1-02"),
        ("EXAM-RC3-B2-25", REPO_ROOT / "training" / "graduation_exam" / "batch2_rc3_out" / "EXAM-RC3-B2-25" / "delivery" / "EXAM-RC3-B2-25"),
    ]
    ctxs = []
    for cid, cdir in cases:
        d5c = CLEAN_ROOT / cid
        ctxs.append({
            "case_id": cid,
            "case_dir": cdir,
            "d5c_dir": d5c,
            "audit_5c": json.loads((d5c / "stage5c_audit.json").read_text(encoding="utf-8")),
            "cad_spec": json.loads((cdir / "cad" / "gearbox_cad_spec.json").read_text(encoding="utf-8")),
            "eng_data": json.loads((cdir / "engineering.json").read_text(encoding="utf-8")),
            "bom_data": json.loads((cdir / "bom.json").read_text(encoding="utf-8")),
        })
    return ctxs


def _run_scenario(
    base_ctx: dict[str, Any],
    sheet_key: str,
    scenario_id: str,
    expected_check_id: str,
    mutator: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    row = next(r for r in base_ctx["audit_5c"]["rows"] if r["sheet_key"] == sheet_key)
    comp = row["compose"]
    d5c = base_ctx["d5c_dir"]
    src_dwg = d5c / row["name"]
    src_dxf = d5c / "_work_5c" / sheet_key / "verify" / "verify_out.dxf"
    src_pdf = src_dwg.with_suffix(".pdf")
    src_png = src_dwg.with_suffix(".png")

    with tempfile.TemporaryDirectory(prefix=f"dfi_{scenario_id}_") as td:
        td_p = Path(td)
        dwg_p = td_p / src_dwg.name
        dxf_p = td_p / "sheet.dxf"
        pdf_p = dwg_p.with_suffix(".pdf")
        png_p = dwg_p.with_suffix(".png")
        shutil.copy2(src_dwg, dwg_p)
        shutil.copy2(src_dxf, dxf_p)
        shutil.copy2(src_pdf, pdf_p)
        shutil.copy2(src_png, png_p)

        env: dict[str, Any] = {
            "dwg_path": dwg_p,
            "dxf_path": dxf_p,
            "pdf_path": pdf_p,
            "png_path": png_p,
            "sheet_key": sheet_key,
            "cad_spec": json.loads(json.dumps(base_ctx["cad_spec"])),
            "eng_data": json.loads(json.dumps(base_ctx["eng_data"])),
            "bom_data": json.loads(json.dumps(base_ctx["bom_data"])),
            "view_bboxes": json.loads(json.dumps(comp.get("view_bboxes") or {})),
            "placed_scale": comp.get("scale"),
            "template_name": comp.get("template"),
            "checklist_path": None,
        }
        mutator(env)

        res = audit_drawing_sheet(**env)
        hit_ids = {f["check_id"] for f in res["findings"]}
        detected = (not res["passed"]) and (expected_check_id in hit_ids)
        return {
            "scenario_id": scenario_id,
            "sheet_key": sheet_key,
            "expected_check_id": expected_check_id,
            "detected": detected,
            "passed": res["passed"],
            "score": res["total_score"],
            "hit_checks": sorted(hit_ids),
        }


def _dxf_edit(fn: Callable[[Any], None]) -> Callable[[dict[str, Any]], None]:
    def _wrap(env: dict[str, Any]) -> None:
        doc = ezdxf.readfile(str(env["dxf_path"]))
        fn(doc)
        doc.saveas(str(env["dxf_path"]))
    return _wrap


def _build_108_scenarios() -> list[tuple[str, str, str, Callable[[dict[str, Any]], None]]]:
    s: list[tuple[str, str, str, Callable[[dict[str, Any]], None]]] = []

    # --- DA1: Dimensioning (15) ---
    def _del_all_dims(doc):
        for d in list(doc.modelspace().query("DIMENSION")):
            doc.modelspace().delete_entity(d)
    for idx, sk in enumerate(("shaft_I", "gear_4", "assembly"), 1):
        s.append((f"DA1_{idx:02d}_missing_dims_{sk}", sk, "DA1_min_dim_count", _dxf_edit(_del_all_dims)))

    def _inject_comma_dim(doc):
        for d in doc.modelspace().query("DIMENSION"):
            d.dxf.text = "25,50"
            break
    s.append(("DA1_04_dim_comma_shaft", "shaft_I", "DA1_no_dim_comma", _dxf_edit(_inject_comma_dim)))
    s.append(("DA1_05_dim_comma_gear", "gear_4", "DA1_no_dim_comma", _dxf_edit(_inject_comma_dim)))

    def _inject_4dec(doc):
        for d in doc.modelspace().query("DIMENSION"):
            d.dxf.text = "φ61.2511"
            break
    s.append(("DA1_06_4dec_shaft", "shaft_I", "DA1_no_4dec_dimension", _dxf_edit(_inject_4dec)))
    s.append(("DA1_07_4dec_gear", "gear_4", "DA1_no_4dec_dimension", _dxf_edit(_inject_4dec)))

    def _close_chain(doc):
        for d in doc.modelspace().query("DIMENSION"):
            if "(" in str(d.dxf.get("text", "")) and "0/" not in str(d.dxf.get("text", "")):
                d.dxf.text = "<>"
    s.append(("DA1_08_closed_chain_shaft_I", "shaft_I", "DA1_open_axial_chain", _dxf_edit(_close_chain)))
    s.append(("DA1_09_closed_chain_shaft_II", "shaft_II", "DA1_open_axial_chain", _dxf_edit(_close_chain)))

    def _strip_key_tol(doc):
        for d in doc.modelspace().query("DIMENSION"):
            t = str(d.dxf.get("text", ""))
            if "0/-0." in t or "+0." in t:
                d.dxf.text = t.split("(")[0].strip()
    s.append(("DA1_10_missing_shaft_key_tol", "shaft_I", "DA1_shaft_keyway_depth_tol", _dxf_edit(_strip_key_tol)))
    s.append(("DA1_11_missing_hub_key_tol", "gear_4", "DA1_gear_keyway_depth_tol", _dxf_edit(_strip_key_tol)))

    def _strip_web_dim(doc):
        for d in list(doc.modelspace().query("DIMENSION")):
            try:
                if abs(d.get_measurement() - 19.5) < 0.2:
                    doc.modelspace().delete_entity(d)
            except Exception:
                pass
    s.append(("DA1_12_missing_web_thickness", "gear_4", "DA1_web_thickness_dim", _dxf_edit(_strip_web_dim)))

    def _strip_cd_tol(doc):
        msp = doc.modelspace()
        for t in msp.query("TEXT"):
            if "±" in t.dxf.text:
                t.dxf.text = t.dxf.text.split("±")[0]
        for d in msp.query("DIMENSION"):
            tx = str(d.dxf.get("text", ""))
            if "±" in tx:
                d.dxf.text = tx.split("±")[0]
    for idx, sk in enumerate(("assembly", "gear_4", "housing_base"), 13):
        s.append((f"DA1_{idx:02d}_missing_cd_tol_{sk}", sk, "DA1_center_distance_tolerance", _dxf_edit(_strip_cd_tol)))

    # --- DA2: Views, Scale & Bounds (13) ---
    s.append(("DA2_01_bad_scale_shaft", "shaft_I", "DA2_standard_scale", lambda e: e.__setitem__("placed_scale", 0.37)))
    s.append(("DA2_02_bad_scale_asm", "assembly", "DA2_standard_scale", lambda e: e.__setitem__("placed_scale", 0.33)))

    def _oob_line(doc):
        doc.modelspace().add_line((-25.0, 50.0), (10.0, 50.0), dxfattribs={"layer": "粗实线"})
    s.append(("DA2_03_geom_oob_shaft", "shaft_I", "DA2_geometry_inside_sheet", _dxf_edit(_oob_line)))
    s.append(("DA2_04_geom_oob_asm", "assembly", "DA2_geometry_inside_sheet", _dxf_edit(_oob_line)))

    s.append(("DA2_05_missing_side_shaft", "shaft_I", "DA2_required_views_present", lambda e: e["view_bboxes"].pop("side", None)))
    s.append(("DA2_06_missing_detail_cap", "endcap_through", "DA2_required_views_present", lambda e: e["view_bboxes"].pop("detail", None)))
    s.append(("DA2_07_view_overlap_asm", "assembly", "DA2_views_non_overlapping",
              lambda e: e["view_bboxes"]["top"].update(e["view_bboxes"]["main"])))
    s.append(("DA2_08_titleblock_overlap_hsg", "housing_base", "DA2_views_non_overlapping",
              lambda e: e["view_bboxes"]["main"].update({"xmin": 660.0, "ymin": 10.0, "xmax": 820.0, "ymax": 60.0})))

    def _bad_layer(doc):
        doc.modelspace().add_line((50, 50), (60, 60), dxfattribs={"layer": "ILLEGAL_LAYER"})
    def _bad_style(doc):
        doc.styles.new("BAD_STYLE")
        doc.modelspace().add_text("X", dxfattribs={"layer": "文字及注释", "style": "BAD_STYLE"})
    def _bad_dimstyle(doc):
        doc.dimstyles.new("BAD_DIM")
        doc.modelspace().add_linear_dim(base=(50, 40), p1=(50, 50), p2=(80, 50), dimstyle="BAD_DIM", dxfattribs={"layer": "尺寸"}).render()
    s.append(("DA2_09_bad_layer_shaft", "shaft_I", "DA2_template_layers_styles_valid", _dxf_edit(_bad_layer)))
    s.append(("DA2_10_bad_layer_cap", "endcap_through", "DA2_template_layers_styles_valid", _dxf_edit(_bad_layer)))
    s.append(("DA2_11_bad_style_gear", "gear_4", "DA2_template_layers_styles_valid", _dxf_edit(_bad_style)))
    s.append(("DA2_12_bad_style_cover", "housing_cover", "DA2_template_layers_styles_valid", _dxf_edit(_bad_style)))
    s.append(("DA2_13_bad_dimstyle_asm", "assembly", "DA2_template_layers_styles_valid", _dxf_edit(_bad_dimstyle)))

    # --- DA3: Sectioning & Hatching (12) ---
    def _del_hatches(doc):
        for h in list(doc.modelspace().query("HATCH")):
            doc.modelspace().delete_entity(h)
    for idx, sk in enumerate(("shaft_I", "shaft_II", "shaft_III", "gear_4", "endcap_through", "assembly"), 1):
        s.append((f"DA3_{idx:02d}_missing_hatch_{sk}", sk, "DA3_required_section_hatches", _dxf_edit(_del_hatches)))

    def _wrong_hatch_layer(doc):
        for h in doc.modelspace().query("HATCH"):
            h.dxf.layer = "粗实线"
            break
    def _wrong_hatch_pat(doc):
        for h in doc.modelspace().query("HATCH"):
            h.set_pattern_fill("HONEY", scale=1.0)
            break
    s.append(("DA3_07_hatch_wrong_layer_shaft", "shaft_I", "DA3_hatch_layer_and_pattern", _dxf_edit(_wrong_hatch_layer)))
    s.append(("DA3_08_hatch_wrong_layer_gear", "gear_4", "DA3_hatch_layer_and_pattern", _dxf_edit(_wrong_hatch_layer)))
    s.append(("DA3_09_hatch_wrong_pat_cap", "endcap_blind", "DA3_hatch_layer_and_pattern", _dxf_edit(_wrong_hatch_pat)))

    def _del_wavy(doc):
        for e in list(doc.modelspace()):
            if e.dxf.layer == "波浪线":
                doc.modelspace().delete_entity(e)
    def _del_aa(doc):
        for t in list(doc.modelspace().query("TEXT")):
            if "A-A" in t.dxf.text:
                doc.modelspace().delete_entity(t)
    s.append(("DA3_10_missing_local_section_asm", "assembly", "DA3_assembly_local_broken_section", _dxf_edit(_del_wavy)))
    s.append(("DA3_11_missing_aa_shaft", "shaft_I", "DA3_section_callout_present", _dxf_edit(_del_aa)))
    s.append(("DA3_12_missing_aa_gear", "gear_4", "DA3_section_callout_present", _dxf_edit(_del_aa)))

    # --- DA4: Tolerances & Fits (15) ---
    def _inject_brg_fit(token: str):
        def _fn(doc):
            doc.modelspace().add_text(f"I轴轴承挡 φ35 {token}", dxfattribs={"layer": "文字及注释", "style": "长仿宋体"})
        return _dxf_edit(_fn)
    s.append(("DA4_01_brg_h7k6_asm", "assembly", "DA4_no_bearing_bilateral_fit", _inject_brg_fit("H7/k6")))
    s.append(("DA4_02_brg_h7js6_asm", "assembly", "DA4_no_bearing_bilateral_fit", _inject_brg_fit("H7/js6")))

    def _chk_brg(token: str):
        def _fn(env):
            cp = env["dwg_path"].parent / "checklist.json"
            cp.write_text(json.dumps({"status": "VERIFIED", "items": [{"target": "轴承内圈", "proposed_spec": token}]}), encoding="utf-8")
            env["checklist_path"] = cp
        return _fn
    s.append(("DA4_03_chk_brg_h7k6", "assembly", "DA4_no_bearing_bilateral_fit", _chk_brg("H7/k6")))
    s.append(("DA4_04_chk_brg_h7js6", "assembly", "DA4_no_bearing_bilateral_fit", _chk_brg("H7/js6")))

    def _strip_txt_token(tok: str):
        def _fn(doc):
            for t in doc.modelspace().query("TEXT"):
                t.dxf.text = t.dxf.text.replace(tok, "XX")
            for d in doc.modelspace().query("DIMENSION"):
                d.dxf.text = str(d.dxf.get("text", "")).replace(tok, "XX")
        return _dxf_edit(_fn)

    s.append(("DA4_05_missing_gear_fit_asm", "assembly", "DA4_gear_shaft_bilateral_fit", _strip_txt_token("H7/k6")))
    s.append(("DA4_06_missing_cap_fit_asm", "assembly", "DA4_endcap_fit_valid", _strip_txt_token("H7/f9")))
    s.append(("DA4_07_missing_n9_shaft", "shaft_I", "DA4_shaft_keyway_n9", _strip_txt_token("N9")))
    s.append(("DA4_08_missing_js9_gear", "gear_4", "DA4_gear_keyway_js9", _strip_txt_token("JS9")))
    s.append(("DA4_09_missing_h7_gear", "gear_4", "DA4_gear_bore_h7", _strip_txt_token("H7")))
    s.append(("DA4_10_missing_f7_cap", "endcap_through", "DA4_endcap_spigot_f7", _strip_txt_token("f7")))
    s.append(("DA4_11_missing_h7_housing", "housing_base", "DA4_housing_bore_h7", _strip_txt_token("H7")))

    def _del_blocks(prefix: str):
        def _fn(doc):
            for ins in list(doc.modelspace().query("INSERT")):
                if ins.dxf.name.startswith(prefix):
                    doc.modelspace().delete_entity(ins)
        return _dxf_edit(_fn)
    s.append(("DA4_12_missing_gdt_shaft", "shaft_I", "DA4_gdt_and_datum_present", _del_blocks("GB_GDT_")))
    s.append(("DA4_13_missing_gdt_gear", "gear_4", "DA4_gdt_and_datum_present", _del_blocks("GB_GDT_")))
    s.append(("DA4_14_missing_gdt_housing", "housing_base", "DA4_gdt_and_datum_present", _del_blocks("GB_GDT_")))
    s.append(("DA4_15_missing_datum_shaft", "shaft_I", "DA4_gdt_and_datum_present", _del_blocks("基准")))

    # --- DA5: Surface Roughness (12) ---
    for idx, sk in enumerate(("shaft_I", "shaft_II", "gear_4", "endcap_through", "housing_base", "housing_cover"), 1):
        s.append((f"DA5_{idx:02d}_missing_qiyu_{sk}", sk, "DA5_general_roughness_with_value", _strip_txt_token("其余")))

    def _blank_gen_ra(doc):
        for ins in doc.modelspace().query("INSERT"):
            if ins.dxf.name == "粗糙度":
                for a in ins.attribs:
                    if a.dxf.tag == "CCD" and a.dxf.text.strip() in ("12.5", "25"):
                        a.dxf.text = ""
    for idx, sk in enumerate(("shaft_I", "gear_4", "endcap_blind"), 7):
        s.append((f"DA5_{idx:02d}_blank_ra_{sk}", sk, "DA5_general_roughness_with_value", _dxf_edit(_blank_gen_ra)))

    def _replace_ra(old_v: str, new_v: str):
        def _fn(doc):
            for ins in doc.modelspace().query("INSERT"):
                if ins.dxf.name == "粗糙度":
                    for a in ins.attribs:
                        if a.dxf.tag == "CCD" and a.dxf.text.strip() == old_v:
                            a.dxf.text = new_v
        return _dxf_edit(_fn)
    s.append(("DA5_10_bad_ra_shaft", "shaft_I", "DA5_functional_ra_1_6", _replace_ra("1.6", "6.3")))
    s.append(("DA5_11_bad_ra_gear", "gear_4", "DA5_functional_ra_1_6", _replace_ra("1.6", "6.3")))
    s.append(("DA5_12_bad_ra_cap", "endcap_through", "DA5_mating_ra_3_2", _replace_ra("3.2", "12.5")))

    # --- DA6: Balloons, Leaders & BOM (14) ---
    s.append(("DA6_01_missing_bom_hdr", "assembly", "DA6_bom_table_complete_sequential", _del_blocks("明细表头")))

    def _trim_bom(doc):
        rows = [e for e in doc.modelspace().query("INSERT") if e.dxf.name == "明细表"]
        for r in rows[:32]:
            doc.modelspace().delete_entity(r)
    def _dup_bom_seq(doc):
        for ins in doc.modelspace().query("INSERT"):
            if ins.dxf.name == "明细表":
                for a in ins.attribs:
                    if a.dxf.tag == "序号" and a.dxf.text.strip() == "2":
                        a.dxf.text = "1"
                        return
    s.append(("DA6_02_insufficient_bom", "assembly", "DA6_bom_table_complete_sequential", _dxf_edit(_trim_bom)))
    s.append(("DA6_03_dup_bom_seq", "assembly", "DA6_bom_table_complete_sequential", _dxf_edit(_dup_bom_seq)))

    def _del_balloons(n: int):
        def _fn(doc):
            cnt = 0
            for c in list(doc.modelspace().query("CIRCLE")):
                if c.dxf.layer == "细实线" and 4.0 <= c.dxf.radius <= 6.0:
                    doc.modelspace().delete_entity(c)
                    cnt += 1
                    if cnt >= n:
                        break
        return _dxf_edit(_fn)
    def _orphan_balloon(new_txt: str):
        def _fn(doc):
            for t in doc.modelspace().query("TEXT"):
                if t.dxf.layer == "文字及注释" and t.dxf.text.strip() == "5":
                    t.dxf.text = new_txt
                    return
        return _dxf_edit(_fn)
    s.append(("DA6_04_del_1_balloon", "assembly", "DA6_bom_balloon_100pct_coverage", _del_balloons(1)))
    s.append(("DA6_05_del_3_balloons", "assembly", "DA6_bom_balloon_100pct_coverage", _del_balloons(3)))
    s.append(("DA6_06_orphan_balloon_99", "assembly", "DA6_bom_balloon_100pct_coverage", _orphan_balloon("99")))
    s.append(("DA6_07_dup_balloon_6", "assembly", "DA6_bom_balloon_100pct_coverage", _orphan_balloon("6")))

    def _inject_crossing(n_cross: int):
        def _fn(doc):
            msp = doc.modelspace()
            for k in range(n_cross):
                y0 = 100.0 + k * 25.0
                c1 = msp.add_circle((100.0, y0), 4.6, dxfattribs={"layer": "细实线"})
                c2 = msp.add_circle((120.0, y0), 4.6, dxfattribs={"layer": "细实线"})
                msp.add_line((100.0, y0 - 4.6), (130.0, y0 - 20.0), dxfattribs={"layer": "细实线"})
                msp.add_line((120.0, y0 - 4.6), (90.0, y0 - 20.0), dxfattribs={"layer": "细实线"})
        return _dxf_edit(_fn)
    for idx in range(8, 12):
        s.append((f"DA6_{idx:02d}_crossing_leaders_{idx-7}", "assembly", "DA6_balloon_leaders_zero_crossings", _inject_crossing(idx - 7)))

    def _tamper_bom_code(target_code_sub: str, bad_code: str):
        def _fn(doc):
            for ins in doc.modelspace().query("INSERT"):
                if ins.dxf.name == "明细表":
                    for a in ins.attribs:
                        if a.dxf.tag == "代号" and target_code_sub in a.dxf.text:
                            a.dxf.text = bad_code
        return _dxf_edit(_fn)
    s.append(("DA6_12_bom_wrong_motor", "assembly", "DA6_bom_matches_engineering", _tamper_bom_code("YE3", "YE2-BAD")))
    s.append(("DA6_13_bom_wrong_brg1", "assembly", "DA6_bom_matches_engineering", _tamper_bom_code("30207", "6207-BAD")))
    s.append(("DA6_14_bom_wrong_brg3", "assembly", "DA6_bom_matches_engineering", _tamper_bom_code("30209", "6209-BAD")))

    # --- DA7: 3D/2D & Deliverables Consistency (13) ---
    s.append(("DA7_01_missing_dwg", "shaft_I", "DA7_three_piece_files_exist", lambda e: e["dwg_path"].unlink()))
    s.append(("DA7_02_missing_pdf", "gear_4", "DA7_three_piece_files_exist", lambda e: e["pdf_path"].unlink()))
    s.append(("DA7_03_missing_png", "assembly", "DA7_three_piece_files_exist", lambda e: e["png_path"].unlink()))
    s.append(("DA7_04_tiny_pdf", "shaft_I", "DA7_vector_pdf_valid", lambda e: e["pdf_path"].write_bytes(b"%PDF-1.4\n")))

    def _twopage_pdf(env):
        d = fitz.open()
        d.new_page()
        d.new_page()
        d.save(str(env["pdf_path"]))
        d.close()
    def _blank_pdf(env):
        d = fitz.open()
        d.new_page(width=420, height=297)
        d.save(str(env["pdf_path"]))
        d.close()
    s.append(("DA7_05_twopage_pdf", "gear_4", "DA7_vector_pdf_valid", _twopage_pdf))
    s.append(("DA7_06_blank_pdf", "assembly", "DA7_vector_pdf_valid", _blank_pdf))

    def _inflate_bbox(env):
        env["view_bboxes"]["main"]["width"] *= 1.25
        env["view_bboxes"]["main"]["height"] *= 1.25
    s.append(("DA7_07_3d_2d_mismatch_asm", "assembly", "DA7_3d_2d_extent_match", _inflate_bbox))
    s.append(("DA7_08_3d_2d_mismatch_shaft", "shaft_I", "DA7_3d_2d_extent_match", _inflate_bbox))
    s.append(("DA7_09_3d_2d_mismatch_gear", "gear_4", "DA7_3d_2d_extent_match", _inflate_bbox))

    def _tamper_gear_z(env):
        env["cad_spec"]["gears"]["gear_4"]["z"] = 199
    def _tamper_pinion_z(env):
        env["cad_spec"]["gears"]["gear_1"]["z"] = 199
    s.append(("DA7_10_gear_table_mismatch_g4", "gear_4", "DA7_gear_table_matches_eng", _tamper_gear_z))
    s.append(("DA7_11_gear_table_mismatch_g1", "shaft_I", "DA7_gear_table_matches_eng", _tamper_pinion_z))

    def _pending_chk(env):
        cp = env["dwg_path"].parent / "checklist.json"
        cp.write_text(json.dumps({"status": "PENDING_HUMAN_REVIEW", "items": []}), encoding="utf-8")
        env["checklist_path"] = cp
    s.append(("DA7_12_pending_chk_asm", "assembly", "DA7_no_pending_checklist", _pending_chk))
    s.append(("DA7_13_pending_chk_gear", "gear_4", "DA7_no_pending_checklist", _pending_chk))

    def _shrunk_pdf(w_mm: float, h_mm: float):
        def _fn(env):
            d = fitz.open()
            p = d.new_page(width=w_mm * 72.0 / 25.4, height=h_mm * 72.0 / 25.4)
            sh = p.new_shape()
            for k in range(55):
                sh.draw_line((10.0, 10.0 + k * 2.0), (200.0, 10.0 + k * 2.0))
            sh.finish(width=0.5)
            sh.commit()
            d.save(str(env["pdf_path"]))
            d.close()
        return _fn
    s.append(("DA7_14_shrunk_pdf_a3", "shaft_I", "DA7_vector_pdf_valid", _shrunk_pdf(172.4, 122.0)))
    s.append(("DA7_15_shrunk_pdf_a1", "assembly", "DA7_vector_pdf_valid", _shrunk_pdf(297.0, 210.0)))

    # --- DA8: Manufacturability & Readability (14) ---
    s.append(("DA8_01_missing_tb", "shaft_I", "DA8_titleblock_valid", _del_blocks("标题栏填写")))
    def _set_tb_attr(tag: str, val: str):
        def _fn(doc):
            for ins in doc.modelspace().query("INSERT"):
                if ins.dxf.name == "标题栏填写":
                    for a in ins.attribs:
                        if a.dxf.tag == tag:
                            a.dxf.text = val
        return _dxf_edit(_fn)
    s.append(("DA8_02_empty_designer", "gear_4", "DA8_titleblock_valid", _set_tb_attr("设计", "")))
    s.append(("DA8_03_placeholder_zhangsan", "assembly", "DA8_titleblock_valid", _set_tb_attr("设计", "张三")))
    s.append(("DA8_04_placeholder_dizuo", "housing_base", "DA8_titleblock_valid", _set_tb_attr("名称", "底座")))

    s.append(("DA8_05_missing_centerhole_std", "shaft_I", "DA8_required_process_notes", _strip_txt_token("GB/T 145-2001")))
    s.append(("DA8_06_missing_hardness_gear", "gear_4", "DA8_required_process_notes", _strip_txt_token("HBW")))
    s.append(("DA8_07_missing_casting_cap", "endcap_through", "DA8_required_process_notes", _strip_txt_token("铸件")))
    s.append(("DA8_08_missing_aging_housing", "housing_base", "DA8_required_process_notes", _strip_txt_token("时效")))
    def _strip_paired_cover(doc):
        for t in doc.modelspace().query("TEXT"):
            t.dxf.text = t.dxf.text.replace("配作", "XX").replace("配镗", "XX")
    s.append(("DA8_09_missing_paired_cover", "housing_cover", "DA8_required_process_notes", _dxf_edit(_strip_paired_cover)))
    s.append(("DA8_10_missing_runin_asm", "assembly", "DA8_required_process_notes", _strip_txt_token("试车")))

    def _inject_dep_gb(code: str):
        def _fn(doc):
            doc.modelspace().add_text(f"按 {code} 执行", dxfattribs={"layer": "文字及注释", "style": "长仿宋体"})
        return _dxf_edit(_fn)
    s.append(("DA8_11_deprecated_1182_2008", "shaft_I", "DA8_no_deprecated_gb_codes", _inject_dep_gb("GB/T 1182-2008")))
    s.append(("DA8_12_deprecated_3077_1999", "gear_4", "DA8_no_deprecated_gb_codes", _inject_dep_gb("GB/T 3077-1999")))

    def _inject_text_pileup(doc):
        msp = doc.modelspace()
        for k in range(6):
            msp.add_text("重叠堆叠测试文字", dxfattribs={"layer": "文字及注释", "style": "长仿宋体", "height": 4.0}).set_placement((120.0, 200.0))
    s.append(("DA8_13_text_pileup_shaft", "shaft_I", "DA8_no_excessive_text_collisions", _dxf_edit(_inject_text_pileup)))
    s.append(("DA8_14_text_pileup_asm", "assembly", "DA8_no_excessive_text_collisions", _dxf_edit(_inject_text_pileup)))

    assert len(s) == 110, f"Expected 110 scenarios, got {len(s)}"
    return s


def run_all() -> dict[str, Any]:
    ctxs = _load_clean_contexts()

    # 1. Clean baseline false-positive rate on all 18 full-pack sheets
    clean_results = []
    for ctx in ctxs:
        pack_res = audit_drawing_pack(ctx["case_dir"], ctx["d5c_dir"])
        for r in pack_res["results"]:
            clean_results.append({"case_id": ctx["case_id"], "sheet_key": r["sheet_key"], "passed": r["passed"], "score": r["total_score"], "findings": r["findings"]})

    clean_total = len(clean_results)
    fp_cnt = sum(1 for r in clean_results if not r["passed"])
    fp_rate = round(100.0 * fp_cnt / max(1, clean_total), 2)

    # 2. 108 fault-injection scenarios
    base_ctx = ctxs[0]
    scenarios = _build_108_scenarios()
    fi_results = [_run_scenario(base_ctx, sk, sid, chk, fn) for sid, sk, chk, fn in scenarios]
    fi_total = len(fi_results)
    fi_det = sum(1 for r in fi_results if r["detected"])
    missed = [r for r in fi_results if not r["detected"]]

    summary = {
        "clean_sheets_total": clean_total,
        "clean_sheets_passed": clean_total - fp_cnt,
        "false_positive_count": fp_cnt,
        "false_positive_rate_pct": fp_rate,
        "fault_scenarios_total": fi_total,
        "fault_scenarios_detected": fi_det,
        "critical_missed_count": len(missed),
        "detection_rate_pct": round(100.0 * fi_det / max(1, fi_total), 2),
        "all_passed": (fp_rate <= 2.0 and len(missed) == 0 and fi_total >= 100 and clean_total >= 15),
        "clean_results": clean_results,
        "missed_scenarios": missed,
        "fault_results": fi_results,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_all()
    print(json.dumps({k: v for k, v in res.items() if k not in ("clean_results", "fault_results")}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if res["all_passed"] else 1)
