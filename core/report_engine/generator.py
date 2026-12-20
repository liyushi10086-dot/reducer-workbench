"""Report Engine orchestrator: generates DOCX, PDF, XLSX, and report_summary.md from Single Source of Truth."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.storage.database import DatabaseManager
from backend.storage.file_manager import FileManager
from core.report_engine.docx_builder import build_docx_bytes
from core.report_engine.extractors import extract_report_context
from core.report_engine.pdf_builder import build_pdf_bytes
from core.report_engine.tables import (
    build_drive_train_rows,
    build_gear_geometry_rows,
    fmt,
)
from core.report_engine.xlsx_builder import build_xlsx_bytes
from shared.schemas import ProjectRequirements


def _rows_to_markdown(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    header = "| " + " | ".join(str(c) for c in rows[0]) + " |"
    sep = "| " + " | ".join("---" for _ in rows[0]) + " |"
    body = ["| " + " | ".join(str(c) for c in r) + " |" for r in rows[1:]]
    return "\n".join([header, sep, *body])


def build_report_summary_markdown(ctx: dict[str, Any]) -> str:
    """Build quick UI preview markdown summary from report context."""
    km = ctx["key_metrics"]
    ver = ctx.get("verification", {})
    lines = [
        f"# 两级圆柱齿轮减速器工程设计摘要 ({ctx['project_id']})",
        "",
        f"- **执行标准**: {ctx['standard_reference']}",
        f"- **数据来源**: {ctx['data_origin']}",
        f"- **电动机**: {km['motor_model']} ({fmt(km['power_kw'], 1)} kW, {fmt(km['motor_rpm'], 1)} r/min)",
        f"- **传动比**: i_total = {fmt(km['i_total'], 4)}, i1 = {fmt(km['i1'], 4)}, i2 = {fmt(km['i2'], 4)}",
        f"- **中心距**: a1 = {fmt(km['a1'], 2)} mm, a2 = {fmt(km['a2'], 2)} mm",
        f"- **法向模数**: mn1 = {fmt(km['mn_1'], 2)} mm, mn2 = {fmt(km['mn_2'], 2)} mm",
        f"- **独立交叉验算**: {ver.get('passed_checks', 0)}/{ver.get('total_checks', 0)} 通过",
        "",
        "## 章节清单",
        *[f"{i}. {ch['title']}" for i, ch in enumerate(ctx["chapters"], start=1)],
        "",
        "## 传动系统参数",
        _rows_to_markdown(build_drive_train_rows(ctx)),
        "",
        "## 齿轮几何与受力参数",
        _rows_to_markdown(build_gear_geometry_rows(ctx)),
        "",
    ]
    return "\n".join(lines)


def generate_reports(
    *,
    project_id: str,
    engineering_data: dict[str, Any] | None = None,
    db: DatabaseManager | None = None,
    file_manager: FileManager | None = None,
    project_requirements: ProjectRequirements | dict[str, Any] | None = None,
    chapters: list[str] | None = None,
    output_dir: str | Path | None = None,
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
    """Generate DOCX, PDF, XLSX, and report_summary.md from Single Source of Truth."""
    if engineering_data is None and db is not None:
        engineering_data = db.get_engineering_data(project_id)
    if not engineering_data:
        raise ValueError(f"No engineering_data available for project {project_id!r}")

    ctx = extract_report_context(
        project_id=project_id,
        engineering_data=engineering_data,
        project_requirements=project_requirements,
        chapters=chapters,
        cad_dir=cad_dir,
        drawing_dir=drawing_dir,
        simulation_dir=simulation_dir,
        extra_cad_images=extra_cad_images,
        extra_drawing_images=extra_drawing_images,
        extra_simulation_images=extra_simulation_images,
        interference_report_path=interference_report_path,
        solver_record_path=solver_record_path,
        assembly_manifest_path=assembly_manifest_path,
        tolerance_report_path=tolerance_report_path,
        traceability_report_path=traceability_report_path,
        bom_path=bom_path,
        stage5c_audit_path=stage5c_audit_path,
        rotation_report_path=rotation_report_path,
    )

    docx_bytes = build_docx_bytes(ctx)
    pdf_bytes = build_pdf_bytes(ctx)
    xlsx_bytes = build_xlsx_bytes(ctx)
    summary_md = build_report_summary_markdown(ctx)

    deliverables: dict[str, bytes] = {
        f"{project_id}_report.docx": docx_bytes,
        f"{project_id}_report.pdf": pdf_bytes,
        f"{project_id}_summary.xlsx": xlsx_bytes,
        "report_summary.md": summary_md.encode("utf-8"),
    }

    paths: dict[str, str] = {}
    artifacts: dict[str, Any] = {}

    if output_dir is not None:
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        for fname, content in deliverables.items():
            fpath = out_path / fname
            fpath.write_bytes(content)
            paths[fname] = str(fpath)

    if file_manager is not None:
        for fname, content in deliverables.items():
            rec = file_manager.save_generated_bytes(
                project_id,
                "report",
                fname,
                content,
                metadata={"chapters": [c["id"] for c in ctx["chapters"]]},
            )
            artifacts[fname] = rec.model_dump()
            if fname not in paths:
                paths[fname] = rec.file_path

    return {
        "project_id": project_id,
        "chapters": [c["title"] for c in ctx["chapters"]],
        "docx_path": paths.get(f"{project_id}_report.docx", ""),
        "pdf_path": paths.get(f"{project_id}_report.pdf", ""),
        "xlsx_path": paths.get(f"{project_id}_summary.xlsx", ""),
        "summary_md_path": paths.get("report_summary.md", ""),
        "paths": paths,
        "artifacts": artifacts,
        "summary_markdown": summary_md,
        "key_metrics": ctx["key_metrics"],
    }
