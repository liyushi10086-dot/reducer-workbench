"""Single Source of Truth data extractor for engineering reports."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared.schemas import ProjectRequirements

ALL_CHAPTERS: list[dict[str, str]] = [
    {"id": "task_requirements", "title": "任务要求"},
    {"id": "design_conditions", "title": "设计条件"},
    {"id": "theoretical_basis", "title": "理论依据"},
    {"id": "calculations", "title": "计算过程与结果"},
    {"id": "cad_modeling", "title": "三维建模与干涉检查"},
    {"id": "engineering_drawing", "title": "工程制图说明"},
    {"id": "simulation_analysis", "title": "有限元/数值仿真分析"},
    {"id": "error_sensitivity", "title": "误差与灵敏度分析"},
    {"id": "conclusions", "title": "结论"},
    {"id": "references", "title": "参考资料"},
    {"id": "appendix", "title": "附录"},
]

DEFAULT_CHAPTER_IDS: list[str] = [c["id"] for c in ALL_CHAPTERS]


def resolve_chapters(
    chapters_config: list[str] | None,
    requirements: ProjectRequirements | dict[str, Any] | None,
) -> list[dict[str, str]]:
    """Select active chapters based on explicit config and project requirements."""
    if chapters_config:
        selected = set(chapters_config)
        return [
            c for c in ALL_CHAPTERS
            if c["id"] in selected or c["title"] in selected
        ]

    # Dynamic selection: include all standard chapters; if requirements explicitly
    # omit simulation/drawing deliverables, still keep them unless configured off.
    active = list(ALL_CHAPTERS)
    if requirements:
        req_dict = (
            requirements.model_dump()
            if isinstance(requirements, ProjectRequirements)
            else dict(requirements)
        )
        deliverables = req_dict.get("deliverables", [])
        if deliverables:
            deliv_text = " ".join(
                f"{d.get('title', '')} {d.get('detail', '')}" for d in deliverables
            ).lower()
            # Keep core chapters always; optional chapters only skipped if explicitly excluded
            if "不要求仿真" in deliv_text or "no simulation" in deliv_text:
                active = [c for c in active if c["id"] != "simulation_analysis"]
    return active


def _read_json_safe(path: Path | None) -> dict[str, Any]:
    if not path or not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _find_existing_files(
    candidates: list[str | Path | None],
) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for item in candidates:
        if not item:
            continue
        p = Path(item)
        if p.exists() and p.is_file():
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                out.append(p)
    return out


def extract_report_context(
    *,
    project_id: str,
    engineering_data: dict[str, Any],
    project_requirements: ProjectRequirements | dict[str, Any] | None = None,
    chapters: list[str] | None = None,
    cad_dir: str | Path | None = None,
    drawing_dir: str | Path | None = None,
    simulation_dir: str | Path | None = None,
    extra_cad_images: list[str | Path] | None = None,
    extra_drawing_images: list[str | Path] | None = None,
    extra_simulation_images: list[str | Path] | None = None,
    interference_report_path: str | Path | None = None,
    solver_record_path: str | Path | None = None,
    assembly_manifest_path: str | Path | None = None,
    tolerance_report_path: str | Path | None = None,
    traceability_report_path: str | Path | None = None,
    bom_path: str | Path | None = None,
    stage5c_audit_path: str | Path | None = None,
    rotation_report_path: str | Path | None = None,
) -> dict[str, Any]:
    """Assemble a normalized Single-Source-of-Truth context for DOCX/PDF/XLSX builders."""
    modules = engineering_data.get("modules", {})
    inputs = engineering_data.get("inputs", {})

    def _msum(mid: str) -> dict[str, Any]:
        mod = modules.get(mid, {})
        if isinstance(mod, dict):
            return mod.get("summary", {})
        return getattr(mod, "summary", {}) or {}

    m1 = _msum("M01_motor_selection")
    m2 = _msum("M02_total_ratio")
    m3 = _msum("M03_ratio_allocation")
    m4 = _msum("M04_shaft_powers")
    m5 = _msum("M05_shaft_speeds")
    m6 = _msum("M06_shaft_torques")
    m7 = _msum("M07_gear_material")
    m8 = _msum("M08_gear_geometry")
    m9 = _msum("M09_contact_fatigue")
    m10 = _msum("M10_bending_fatigue")
    m11 = _msum("M11_shaft_design")
    m12 = _msum("M12_shaft_loads_plots")
    m13 = _msum("M13_shaft_strength")
    m14 = _msum("M14_bearing_selection")
    m15 = _msum("M15_bearing_life")
    m16 = _msum("M16_flat_keys")
    m17 = _msum("M17_coupling_selection")
    m18 = _msum("M18_housing_design")
    m19 = _msum("M19_lubrication_sealing")

    motor = m1.get("motor", {})
    s1 = m8.get("stage1", {})
    s2 = m8.get("stage2", {})

    # Collect plots from M12
    m12_mod = modules.get("M12_shaft_loads_plots", {})
    m12_plots = (
        m12_mod.get("plots", [])
        if isinstance(m12_mod, dict)
        else getattr(m12_mod, "plots", []) or []
    )
    shaft_plot_files = _find_existing_files(list(m12_plots))

    # Locate CAD artifacts
    cad_base = Path(cad_dir) if cad_dir else None
    cad_candidates: list[str | Path | None] = list(extra_cad_images or [])
    if cad_base and cad_base.exists():
        for name in ("cad_isometric.png", "cad_exploded.png", "cad_section.png"):
            cad_candidates.append(cad_base / name)
        if not interference_report_path:
            interference_report_path = cad_base / "interference_report.json"
        if not assembly_manifest_path:
            assembly_manifest_path = cad_base / "assembly_manifest.json"
    cad_images = _find_existing_files(cad_candidates)
    interference_report = _read_json_safe(
        Path(interference_report_path) if interference_report_path else None
    )
    assembly_manifest = _read_json_safe(
        Path(assembly_manifest_path) if assembly_manifest_path else None
    )

    # Locate drawing previews
    draw_base = Path(drawing_dir) if drawing_dir else None
    draw_candidates: list[str | Path | None] = list(extra_drawing_images or [])
    if draw_base and draw_base.exists():
        draw_candidates.extend(sorted(draw_base.glob("*.png")))
    drawing_images = _find_existing_files(draw_candidates)

    # Locate simulation plots and solver_record.json
    sim_base = Path(simulation_dir) if simulation_dir else None
    sim_candidates: list[str | Path | None] = list(extra_simulation_images or [])
    if sim_base and sim_base.exists():
        sim_candidates.extend(sorted(sim_base.rglob("*.png")))
        if not solver_record_path:
            cand = sim_base / "solver_record.json"
            if cand.exists():
                solver_record_path = cand
            else:
                found = list(sim_base.rglob("solver_record.json"))
                if found:
                    solver_record_path = found[0]
    simulation_images = _find_existing_files(sim_candidates)
    solver_record = _read_json_safe(
        Path(solver_record_path) if solver_record_path else None
    )

    req_dict: dict[str, Any] = {}
    if project_requirements:
        req_dict = (
            project_requirements.model_dump()
            if isinstance(project_requirements, ProjectRequirements)
            else dict(project_requirements)
        )

    key_metrics = {
        "power_kw": float(motor.get("power_kw", m1.get("P_d_kW", 0.0) or 0.0)),
        "motor_model": str(motor.get("model", "")),
        "motor_rpm": float(motor.get("full_load_rpm", m2.get("n_m", 0.0) or 0.0)),
        "P_w_kW": float(m1.get("P_w_kW", 0.0) or 0.0),
        "P_d_kW": float(m1.get("P_d_kW", 0.0) or 0.0),
        "eta_total": float(m1.get("eta_total", 0.0) or 0.0),
        "i_total": float(m2.get("i_total", 0.0) or 0.0),
        "i1": float(m3.get("i1", 0.0) or 0.0),
        "i2": float(m3.get("i2", 0.0) or 0.0),
        "P_I": float(m4.get("P_I", 0.0) or 0.0),
        "P_II": float(m4.get("P_II", 0.0) or 0.0),
        "P_III": float(m4.get("P_III", 0.0) or 0.0),
        "n_I": float(m5.get("n_I", 0.0) or 0.0),
        "n_II": float(m5.get("n_II", 0.0) or 0.0),
        "n_III": float(m5.get("n_III", 0.0) or 0.0),
        "T_I": float(m6.get("T_I_Nm", 0.0) or 0.0),
        "T_II": float(m6.get("T_II_Nm", 0.0) or 0.0),
        "T_III": float(m6.get("T_III_Nm", 0.0) or 0.0),
        "a1": float(m8.get("a1_mm", s1.get("a_mm", 0.0)) or 0.0),
        "a2": float(m8.get("a2_mm", s2.get("a_mm", 0.0)) or 0.0),
        "mn_1": float(s1.get("mn_mm", 0.0) or 0.0),
        "mn_2": float(s2.get("mn_mm", 0.0) or 0.0),
        "gear_type": str(m8.get("gear_type", inputs.get("gear_type", "helical"))),
    }

    active_chapters = resolve_chapters(chapters, req_dict or None)

    # Auto-discover Stage 12A sidecar reports from case directory if not explicitly supplied
    case_root = None
    for cand_dir in (cad_base, draw_base, sim_base):
        if cand_dir is not None:
            case_root = cand_dir.parent
            break
    if case_root is not None:
        if not tolerance_report_path and (case_root / "tolerance_and_reliability.json").exists():
            tolerance_report_path = case_root / "tolerance_and_reliability.json"
        if not traceability_report_path and (case_root / "source_traceability.json").exists():
            traceability_report_path = case_root / "source_traceability.json"
        if not bom_path and (case_root / "bom.json").exists():
            bom_path = case_root / "bom.json"
        if not stage5c_audit_path and (case_root / "drawings_5c" / "stage5c_audit.json").exists():
            stage5c_audit_path = case_root / "drawings_5c" / "stage5c_audit.json"
        if not rotation_report_path and (case_root / "rotation_report.json").exists():
            rotation_report_path = case_root / "rotation_report.json"

    tolerance_report = _read_json_safe(Path(tolerance_report_path) if tolerance_report_path else None)
    traceability_report = _read_json_safe(Path(traceability_report_path) if traceability_report_path else None)
    if traceability_report:
        from plugins.gearbox.traceability import _has_missing_token

        tr_entries = traceability_report.get("entries", [])
        all_ok = bool(tr_entries) and all(
            bool(e.get("verified")) and not _has_missing_token(e.get("value"))
            for e in tr_entries
        )
        if not all_ok:
            traceability_report["all_sources_verified"] = False
    stage5c_audit = _read_json_safe(Path(stage5c_audit_path) if stage5c_audit_path else None)
    rotation_report = _read_json_safe(Path(rotation_report_path) if rotation_report_path else None)
    bom_items: list[dict[str, Any]] = []
    if bom_path and Path(bom_path).exists():
        try:
            loaded_bom = json.loads(Path(bom_path).read_text(encoding="utf-8"))
            if isinstance(loaded_bom, list):
                bom_items = loaded_bom
        except Exception:
            pass

    raw_origin = str(engineering_data.get("data_origin", "COMPUTED"))
    if raw_origin == "TEST_BENCHMARK_DATA":
        resolved_origin = raw_origin
    elif traceability_report.get("all_sources_verified") is True:
        resolved_origin = "用户任务书 / GB 标准溯源已核验"
    elif "UNVERIFIED" in raw_origin or "DRAFT" in raw_origin:
        resolved_origin = "课程设计草稿 / 待核验"
    else:
        resolved_origin = raw_origin

    return {
        "project_id": project_id,
        "discipline": engineering_data.get("discipline", "gearbox"),
        "standard_reference": engineering_data.get(
            "standard_reference",
            "GB/T 3480-1997 / 濮良贵《机械设计》第10版",
        ),
        "data_origin": resolved_origin,
        "inputs": inputs,
        "modules": modules,
        "summaries": {
            "M01": m1, "M02": m2, "M03": m3, "M04": m4, "M05": m5,
            "M06": m6, "M07": m7, "M08": m8, "M09": m9, "M10": m10,
            "M11": m11, "M12": m12, "M13": m13, "M14": m14, "M15": m15,
            "M16": m16, "M17": m17, "M18": m18, "M19": m19,
        },
        "key_metrics": key_metrics,
        "verification": engineering_data.get("verification", {}),
        "cad_spec": engineering_data.get("cad_spec", {}),
        "requirements": req_dict,
        "chapters": active_chapters,
        "shaft_plot_files": shaft_plot_files,
        "cad_images": cad_images,
        "drawing_images": drawing_images,
        "simulation_images": simulation_images,
        "interference_report": interference_report,
        "assembly_manifest": assembly_manifest,
        "solver_record": solver_record,
        "tolerance_report": tolerance_report,
        "traceability_report": traceability_report,
        "stage5c_audit": stage5c_audit,
        "rotation_report": rotation_report,
        "bom_items": bom_items,
    }
