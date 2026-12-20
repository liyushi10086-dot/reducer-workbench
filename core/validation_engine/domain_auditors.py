"""Five independent QA domain auditors (Document, Calculation, CAD, Simulation, Report)."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import docx
import openpyxl
import trimesh

from backend.storage.database import DatabaseManager
from backend.storage.file_manager import sha256_file
from plugins.gearbox.verifier import verify_gearbox_store
from shared.schemas import EngineeringDataStore, ProjectRequirements, ValidationCheckItem


def _chk(
    check_id: str,
    domain: str,
    name: str,
    passed: bool,
    *,
    severity: str = "error",
    expected: Any = None,
    actual: Any = None,
    message: str = "",
) -> ValidationCheckItem:
    return ValidationCheckItem(
        check_id=check_id,
        domain=domain,
        name=name,
        passed=bool(passed),
        severity=severity,
        expected=expected,
        actual=actual,
        message=message,
    )


def _has_nan_or_inf(obj: Any) -> list[str]:
    bad: list[str] = []

    def _walk(val: Any, path: str) -> None:
        if isinstance(val, float):
            if math.isnan(val) or math.isinf(val):
                bad.append(f"{path}={val}")
        elif isinstance(val, dict):
            for k, v in val.items():
                _walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(val, (list, tuple)):
            for idx, v in enumerate(val):
                _walk(v, f"{path}[{idx}]")

    _walk(obj, "")
    return bad


def audit_document_domain(
    *,
    project_id: str,
    db: DatabaseManager | None,
    requirements: ProjectRequirements | dict[str, Any] | None,
    document_dir: str | Path | None = None,
    traceability_path: str | Path | None = None,
) -> list[ValidationCheckItem]:
    """Audit Document QA: requirement coverage, blocking info, traceability JSON, file integrity."""
    items: list[ValidationCheckItem] = []

    req_dict: dict[str, Any] = {}
    if requirements is not None:
        req_dict = (
            requirements.model_dump()
            if isinstance(requirements, ProjectRequirements)
            else dict(requirements)
        )
    elif document_dir and (Path(document_dir) / "project_requirements.json").exists():
        req_dict = json.loads(
            (Path(document_dir) / "project_requirements.json").read_text(encoding="utf-8")
        )

    has_req = bool(req_dict.get("design_requirements") or req_dict.get("parameters"))
    items.append(_chk(
        "DOC-01", "document", "Requirement coverage",
        has_req,
        expected="Non-empty design_requirements or parameters",
        actual=len(req_dict.get("design_requirements", [])) + len(req_dict.get("parameters", [])),
        message="Project requirements extracted" if has_req else "Missing extracted requirements",
    ))

    missing = req_dict.get("missing_information", [])
    blocking = [m for m in missing if isinstance(m, dict) and m.get("severity", "blocking") == "blocking"]
    items.append(_chk(
        "DOC-02", "document", "No blocking missing info",
        len(blocking) == 0,
        expected=0,
        actual=len(blocking),
        message="No blocking missing parameters" if not blocking else f"Blocking items: {[b.get('param_name') for b in blocking]}",
    ))

    trace_file: Path | None = Path(traceability_path) if traceability_path else None
    if not trace_file and document_dir:
        for cand_name in ("requirement_traceability.json", "traceability.json"):
            cand = Path(document_dir) / cand_name
            if cand.exists():
                trace_file = cand
                break
    if not trace_file and db is not None:
        for art in db.list_artifacts(project_id):
            if "traceability" in art.filename.lower() and Path(art.file_path).exists():
                trace_file = Path(art.file_path)
                break
    trace_ok = bool(trace_file and trace_file.exists())
    items.append(_chk(
        "DOC-03", "document", "Traceability JSON existence",
        trace_ok,
        expected="traceability JSON exists",
        actual=str(trace_file) if trace_file else None,
        message="Requirement traceability JSON found" if trace_ok else "Traceability JSON not found",
    ))

    docs = db.list_documents(project_id) if db is not None else []
    integrity_ok = True
    bad_docs: list[str] = []
    for d in docs:
        p = Path(d.stored_path)
        if not p.exists() or sha256_file(p) != d.sha256:
            integrity_ok = False
            bad_docs.append(d.filename)
    items.append(_chk(
        "DOC-04", "document", "Original document file integrity",
        integrity_ok,
        expected="All uploaded documents match SHA-256",
        actual=f"{len(docs)} docs checked, bad={bad_docs}",
        message="File integrity verified" if integrity_ok else f"Corrupted/missing: {bad_docs}",
    ))
    return items


def audit_calculation_domain(
    *,
    engineering_data: dict[str, Any] | None,
) -> list[ValidationCheckItem]:
    """Audit Calculation QA: NaN/Inf, unit consistency, independent verifier, strength checks."""
    items: list[ValidationCheckItem] = []
    if not engineering_data:
        items.append(_chk(
            "CALC-01", "calculation", "Engineering data present",
            False, message="No engineering_data found in database",
        ))
        return items

    modules = engineering_data.get("modules", {})
    mod_count_ok = len(modules) == 19
    items.append(_chk(
        "CALC-01", "calculation", "19 Gearbox modules present",
        mod_count_ok, expected=19, actual=len(modules),
        message=f"Found {len(modules)} calculation modules",
    ))

    nan_list = _has_nan_or_inf(engineering_data)
    items.append(_chk(
        "CALC-02", "calculation", "No NaN or Inf values",
        len(nan_list) == 0, expected=0, actual=len(nan_list),
        message="All numeric values finite" if not nan_list else f"Invalid values: {nan_list[:5]}",
    ))

    # Unit consistency check across module steps
    unit_ok = True
    for mod in modules.values():
        steps = mod.get("steps", []) if isinstance(mod, dict) else getattr(mod, "steps", [])
        for st in steps:
            units = st.get("units", {}) if isinstance(st, dict) else getattr(st, "units", {})
            if not units:
                unit_ok = False
                break
    items.append(_chk(
        "CALC-03", "calculation", "Step unit metadata consistency",
        unit_ok, expected="All calculation steps declare units", actual=unit_ok,
        message="Unit metadata present on all steps" if unit_ok else "Some calculation steps lack unit metadata",
    ))

    # Independent cross-verifier
    ver_passed = False
    ver_msg = ""
    try:
        store = EngineeringDataStore(**engineering_data)
        ver_res = verify_gearbox_store(store)
        ver_passed = bool(ver_res.get("passed", False))
        ver_msg = f"{ver_res.get('passed_checks', 0)}/{ver_res.get('total_checks', 0)} verifier checks passed"
    except Exception as exc:
        ver_msg = f"Verifier error: {exc}"
    items.append(_chk(
        "CALC-04", "calculation", "Independent cross-verifier (verify_gearbox_store)",
        ver_passed, expected=True, actual=ver_passed, message=ver_msg,
    ))

    # Strength pass/fail across gears, shafts, bearings, keys, couplings
    strength_mods = (
        "M09_contact_fatigue",
        "M10_bending_fatigue",
        "M13_shaft_strength",
        "M15_bearing_life",
        "M16_flat_keys",
        "M17_coupling_selection",
    )
    failed_mods = [
        m for m in strength_mods
        if not bool((modules.get(m, {}) if isinstance(modules.get(m, {}), dict) else {}).get("passed", False))
    ]
    items.append(_chk(
        "CALC-05", "calculation", "Strength & life checks (gears/shafts/bearings/keys/couplings)",
        len(failed_mods) == 0,
        expected="All 6 strength/life modules pass",
        actual="All passed" if not failed_mods else f"Failed: {failed_mods}",
        message="All strength & fatigue life checks passed" if not failed_mods else f"Failed modules: {failed_mods}",
    ))
    return items


def audit_cad_domain(
    *,
    engineering_data: dict[str, Any] | None,
    cad_dir: str | Path | None = None,
) -> list[ValidationCheckItem]:
    """Audit CAD QA: .prt/.stp/.stl/.glb existence, ISO-10303-21, trimesh.load, a1/a2, offline_mode."""
    items: list[ValidationCheckItem] = []
    cdir = Path(cad_dir) if cad_dir else None
    if not cdir or not cdir.exists():
        items.append(_chk(
            "CAD-01", "cad", "CAD output directory exists",
            False, expected="Existing CAD directory", actual=str(cdir),
            message="CAD output directory not found",
        ))
        return items

    prt_files = list(cdir.rglob("*.prt"))
    stp_files = list(cdir.rglob("*.stp")) + list(cdir.rglob("*.step"))
    stl_files = list(cdir.rglob("*.stl"))
    glb_files = list(cdir.rglob("*.glb"))

    all_formats = bool(prt_files and stp_files and stl_files and glb_files)
    items.append(_chk(
        "CAD-01", "cad", "CAD deliverables (.prt/.stp/.stl/.glb) exist",
        all_formats,
        expected="prt, stp, stl, glb all present",
        actual=f"prt={len(prt_files)}, stp={len(stp_files)}, stl={len(stl_files)}, glb={len(glb_files)}",
        message="All required CAD file formats present" if all_formats else "Missing one or more CAD formats",
    ))

    # STEP header check
    stp_ok = False
    stp_head = ""
    if stp_files:
        try:
            stp_head = stp_files[0].read_text(encoding="utf-8", errors="ignore")[:64].strip()
            stp_ok = stp_head.startswith("ISO-10303-21;")
        except Exception:
            stp_ok = False
    items.append(_chk(
        "CAD-02", "cad", "STEP header starts with ISO-10303-21;",
        stp_ok, expected="ISO-10303-21;", actual=stp_head[:20],
        message="Valid STEP ISO-10303-21 header" if stp_ok else "Invalid or missing STEP file",
    ))

    # GLB trimesh load check
    glb_ok = False
    glb_info = ""
    if glb_files:
        try:
            loaded = trimesh.load(str(glb_files[0]))
            if isinstance(loaded, trimesh.Scene):
                glb_ok = len(loaded.geometry) > 0
                glb_info = f"Scene with {len(loaded.geometry)} geometries"
            elif isinstance(loaded, trimesh.Trimesh):
                glb_ok = len(loaded.vertices) > 0
                glb_info = f"Mesh with {len(loaded.vertices)} vertices"
        except Exception as exc:
            glb_info = f"trimesh.load error: {exc}"
    items.append(_chk(
        "CAD-03", "cad", "GLB loads non-empty via trimesh.load()",
        glb_ok, expected="Non-empty trimesh Scene/Mesh", actual=glb_info,
        message="GLB geometry verified" if glb_ok else f"GLB load failed: {glb_info}",
    ))

    # Center distance & offline_mode in assembly_manifest.json / interference_report.json
    manifest_path = cdir / "assembly_manifest.json"
    inter_path = cdir / "interference_report.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    inter = json.loads(inter_path.read_text(encoding="utf-8")) if inter_path.exists() else {}

    offline_ok = bool(manifest.get("offline_mode") is True or inter.get("offline_mode") is True)
    if manifest and manifest.get("offline_mode") is not True:
        offline_ok = False
    if inter and inter.get("offline_mode") is not True:
        offline_ok = False
    items.append(_chk(
        "CAD-04", "cad", "CAD offline_mode == true verified",
        offline_ok, expected=True,
        actual={"manifest": manifest.get("offline_mode"), "interference": inter.get("offline_mode")},
        message="NX/CAD offline_mode verified" if offline_ok else "offline_mode not verified as true",
    ))

    # Center distance consistency
    geo = (engineering_data or {}).get("modules", {}).get("M08_gear_geometry", {}).get("summary", {})
    exp_a1 = float(geo.get("a1_mm", 0.0) or 0.0)
    exp_a2 = float(geo.get("a2_mm", 0.0) or 0.0)
    cd = inter.get("center_distances") or manifest.get("center_distances") or {}
    act_a1 = float(cd.get("a1", 0.0) or 0.0)
    act_a2 = float(cd.get("a2", 0.0) or 0.0)
    cd_ok = (
        exp_a1 > 0 and exp_a2 > 0
        and abs(act_a1 - exp_a1) <= 0.1
        and abs(act_a2 - exp_a2) <= 0.1
    )
    items.append(_chk(
        "CAD-05", "cad", "Center distance a1/a2 consistency",
        cd_ok,
        expected={"a1": exp_a1, "a2": exp_a2},
        actual={"a1": act_a1, "a2": act_a2},
        message="CAD center distances match calculation" if cd_ok else "Center distance mismatch",
    ))

    inter_ok = bool(inter) and inter.get("interference_count") == 0 and inter.get("status") == "PASS"
    items.append(_chk(
        "CAD-06", "cad", "Assembly interference check PASS",
        inter_ok, expected="status=PASS, interference_count=0",
        actual={"status": inter.get("status"), "count": inter.get("interference_count")},
        message="Zero assembly interferences" if inter_ok else "Interference check failed or missing",
    ))
    return items


def audit_simulation_domain(
    *,
    sim_dir: str | Path | None = None,
) -> list[ValidationCheckItem]:
    """Audit Simulation QA: solver_record.json, converged==True, offline_mode==True, physical sanity."""
    items: list[ValidationCheckItem] = []
    sdir = Path(sim_dir) if sim_dir else None
    rec_path: Path | None = None
    if sdir and sdir.exists():
        cand = sdir / "solver_record.json"
        if cand.exists():
            rec_path = cand
        else:
            found = list(sdir.rglob("solver_record.json"))
            if found:
                rec_path = found[0]

    present = bool(rec_path and rec_path.exists())
    items.append(_chk(
        "SIM-01", "simulation", "solver_record.json present",
        present, expected="solver_record.json exists", actual=str(rec_path) if rec_path else None,
        message="solver_record.json found" if present else "solver_record.json missing",
    ))
    if not present or rec_path is None:
        return items

    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    conv_ok = rec.get("converged") is True
    items.append(_chk(
        "SIM-02", "simulation", "Solver converged == True",
        conv_ok, expected=True, actual=rec.get("converged"),
        message="Simulation converged" if conv_ok else "Simulation did not converge",
    ))

    off_ok = rec.get("offline_mode") is True
    items.append(_chk(
        "SIM-03", "simulation", "Simulation offline_mode == True",
        off_ok, expected=True, actual=rec.get("offline_mode"),
        message="Simulation offline_mode verified" if off_ok else "Simulation offline_mode not true",
    ))

    summary = rec.get("summary", {})
    sanity_ok = bool(summary) and len(_has_nan_or_inf(summary)) == 0
    bad_shafts: list[str] = []
    for k, v in summary.items():
        if isinstance(v, dict) and "y_max_mm" in v:
            ymax = float(v["y_max_mm"])
            ylim = float(v.get("allowable_deflection_mm", 1.0))
            if not (0.0 < ymax <= ylim) or not v.get("stiffness_passed", True) or not v.get("strength_passed", True):
                sanity_ok = False
                bad_shafts.append(k)
    items.append(_chk(
        "SIM-04", "simulation", "Physical sanity (positive stiffness, finite deflection within limits)",
        sanity_ok, expected="All deflections finite, positive, within limits",
        actual="OK" if sanity_ok else f"Failed: {bad_shafts}",
        message="Physical sanity verified" if sanity_ok else f"Sanity check failed: {bad_shafts}",
    ))
    return items


def _extract_numbers_from_text(text: str) -> list[float]:
    return [float(m) for m in re.findall(r"-?\d+(?:\.\d+)?", text)]


def _number_present(target: float, candidates: list[float], rel_tol: float = 0.01) -> bool:
    for c in candidates:
        if abs(c - target) <= max(1e-3, abs(target) * rel_tol):
            return True
    return False


def audit_report_domain(
    *,
    engineering_data: dict[str, Any] | None,
    docx_path: str | Path | None = None,
    xlsx_path: str | Path | None = None,
) -> list[ValidationCheckItem]:
    """Audit Report QA: read DOCX and XLSX back from disk and verify numbers, images, and tables."""
    items: list[ValidationCheckItem] = []
    if not engineering_data:
        items.append(_chk("REP-01", "report", "Engineering data available for report QA", False))
        return items

    mods = engineering_data.get("modules", {})
    m1 = mods.get("M01_motor_selection", {}).get("summary", {})
    m3 = mods.get("M03_ratio_allocation", {}).get("summary", {})
    m6 = mods.get("M06_shaft_torques", {}).get("summary", {})
    m8 = mods.get("M08_gear_geometry", {}).get("summary", {})
    s1 = m8.get("stage1", {})
    s2 = m8.get("stage2", {})

    expected_vals = {
        "power_kw": float(m1.get("motor", {}).get("power_kw", m1.get("P_d_kW", 0.0))),
        "i1": float(m3.get("i1", 0.0)),
        "i2": float(m3.get("i2", 0.0)),
        "a1": float(m8.get("a1_mm", s1.get("a_mm", 0.0))),
        "a2": float(m8.get("a2_mm", s2.get("a_mm", 0.0))),
        "mn": float(s1.get("mn_mm", 0.0)),
        "T_I": float(m6.get("T_I_Nm", 0.0)),
        "T_III": float(m6.get("T_III_Nm", 0.0)),
    }

    # 1. Read DOCX back from disk
    dpath = Path(docx_path) if docx_path else None
    if not dpath or not dpath.exists():
        items.append(_chk("REP-01", "report", "DOCX file exists on disk", False, actual=str(dpath)))
    else:
        doc = docx.Document(str(dpath))
        has_tables = len(doc.tables) > 0
        has_images = len(doc.inline_shapes) > 0
        items.append(_chk(
            "REP-01", "report", "DOCX contains embedded tables and images",
            has_tables and has_images,
            expected="tables > 0 and inline_shapes > 0",
            actual={"tables": len(doc.tables), "images": len(doc.inline_shapes)},
            message="DOCX tables & embedded images verified" if (has_tables and has_images) else "Missing tables or images in DOCX",
        ))

        all_text_parts = [p.text for p in doc.paragraphs]
        for tbl in doc.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    all_text_parts.append(cell.text)
        docx_nums = _extract_numbers_from_text("\n".join(all_text_parts))
        missing_in_docx = [
            k for k, v in expected_vals.items()
            if not _number_present(v, docx_nums, rel_tol=0.01)
        ]
        items.append(_chk(
            "REP-02", "report", "DOCX key engineering numbers match engineering_data",
            len(missing_in_docx) == 0,
            expected=expected_vals,
            actual=f"Missing/mismatched: {missing_in_docx}" if missing_in_docx else "All matched",
            message="All DOCX numbers match Single Source of Truth" if not missing_in_docx else f"Mismatch in DOCX: {missing_in_docx}",
        ))

    # 2. Read XLSX back from disk
    xpath = Path(xlsx_path) if xlsx_path else None
    if not xpath or not xpath.exists():
        items.append(_chk("REP-03", "report", "XLSX file exists on disk", False, actual=str(xpath)))
    else:
        wb = openpyxl.load_workbook(str(xpath), data_only=False)
        ws1 = wb["Input & Motor"]
        ws2 = wb["Gear Parameters"]
        ws3 = wb["Shafts, Bearings & Keys"]
        ws5 = wb["Formula Cross-Checks"]

        # Map key -> value from Sheet 1 & Sheet 2 & Sheet 3
        xlsx_map: dict[str, float] = {}
        for row in ws1.iter_rows(min_row=2, values_only=True):
            if row and row[1] and isinstance(row[2], (int, float)):
                xlsx_map[str(row[1])] = float(row[2])
        for row in ws2.iter_rows(min_row=2, values_only=True):
            if row and row[1] and isinstance(row[2], (int, float)):
                if row[1] == "a":
                    xlsx_map["a1"] = float(row[2])
                    if isinstance(row[3], (int, float)):
                        xlsx_map["a2"] = float(row[3])
                elif row[1] == "mn":
                    xlsx_map["mn"] = float(row[2])
        for row in ws3.iter_rows(min_row=2, values_only=True):
            if row and row[0] == "shaft_I" and isinstance(row[3], (int, float)):
                xlsx_map["T_I"] = float(row[3])
            elif row and row[0] == "shaft_III" and isinstance(row[3], (int, float)):
                xlsx_map["T_III"] = float(row[3])

        mismatched_xlsx: dict[str, Any] = {}
        for k, exp_v in expected_vals.items():
            act_v = xlsx_map.get(k)
            if act_v is None or abs(act_v - exp_v) > max(1e-4, abs(exp_v) * 0.005):
                mismatched_xlsx[k] = {"expected": exp_v, "actual": act_v}

        has_formulas = any(
            isinstance(ws5.cell(row=r, column=5).value, str) and str(ws5.cell(row=r, column=5).value).startswith("=")
            for r in range(2, 8)
        )
        items.append(_chk(
            "REP-03", "report", "XLSX key engineering numbers match engineering_data",
            len(mismatched_xlsx) == 0,
            expected=expected_vals,
            actual=mismatched_xlsx if mismatched_xlsx else "All matched",
            message="All XLSX values match Single Source of Truth" if not mismatched_xlsx else f"XLSX tamper/mismatch detected: {mismatched_xlsx}",
        ))
        items.append(_chk(
            "REP-04", "report", "XLSX live Excel formula cross-checks present",
            has_formulas,
            expected="Formulas starting with '=' in Formula Cross-Checks",
            actual=has_formulas,
            message="Excel cross-check formulas verified" if has_formulas else "Missing Excel formulas",
        ))

    return items
