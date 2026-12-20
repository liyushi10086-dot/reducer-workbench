"""Independent 5-domain QA auditor: Document, Calculation, CAD, Simulation, Report."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.storage.database import DatabaseManager
from backend.storage.file_manager import FileManager
from core.validation_engine.domain_auditors import (
    audit_cad_domain,
    audit_calculation_domain,
    audit_document_domain,
    audit_report_domain,
    audit_simulation_domain,
)
from core.validation_engine.pdf_exporter import generate_validation_pdf
from shared.schemas import (
    ProjectRequirements,
    ValidationCheckItem,
    ValidationDomainSummary,
    ValidationReport,
)


def _summarize_domain(domain: str, items: list[ValidationCheckItem]) -> ValidationDomainSummary:
    total = len(items)
    passed_cnt = sum(1 for i in items if i.passed)
    failed_cnt = sum(1 for i in items if not i.passed and i.severity == "error")
    warn_cnt = sum(1 for i in items if not i.passed and i.severity == "warning")
    return ValidationDomainSummary(
        domain=domain,
        passed=(failed_cnt == 0 and total > 0),
        total_checks=total,
        passed_checks=passed_cnt,
        failed_checks=failed_cnt,
        warning_checks=warn_cnt,
        items=items,
    )


def _resolve_report_files(
    *,
    project_id: str,
    db: DatabaseManager | None,
    report_dir: str | Path | None,
    docx_path: str | Path | None,
    xlsx_path: str | Path | None,
) -> tuple[Path | None, Path | None]:
    dpath = Path(docx_path) if docx_path else None
    xpath = Path(xlsx_path) if xlsx_path else None
    if report_dir:
        rdir = Path(report_dir)
        if not dpath:
            cands = sorted(rdir.glob("*.docx"))
            if cands:
                dpath = cands[0]
        if not xpath:
            cands = sorted(rdir.glob("*.xlsx"))
            if cands:
                xpath = cands[0]
    if db is not None:
        if not dpath:
            for art in db.list_artifacts(project_id, "report"):
                if art.filename.lower().endswith(".docx") and Path(art.file_path).exists():
                    dpath = Path(art.file_path)
                    break
        if not xpath:
            for art in db.list_artifacts(project_id, "report"):
                if art.filename.lower().endswith(".xlsx") and Path(art.file_path).exists():
                    xpath = Path(art.file_path)
                    break
    return dpath, xpath


def _build_summary_markdown(report: ValidationReport) -> str:
    status = "PASS" if report.overall_passed else "FAIL"
    lines = [
        f"# 独立质量验证报告 ({report.project_id})",
        "",
        f"- **Report ID**: {report.report_id}",
        f"- **Overall**: **{status}** ({report.passed_checks}/{report.total_checks} checks passed)",
        "",
        "| Domain | Status | Passed | Failed |",
        "| --- | --- | --- | --- |",
    ]
    for dname, dsum in report.domains.items():
        lines.append(
            f"| {dname} | {'PASS' if dsum.passed else 'FAIL'} | {dsum.passed_checks}/{dsum.total_checks} | {dsum.failed_checks} |"
        )
    return "\n".join(lines)


def run_full_validation(
    project_id: str,
    db: DatabaseManager | None = None,
    file_manager: FileManager | None = None,
    *,
    engineering_data: dict[str, Any] | None = None,
    requirements: ProjectRequirements | dict[str, Any] | None = None,
    document_dir: str | Path | None = None,
    traceability_path: str | Path | None = None,
    cad_dir: str | Path | None = None,
    sim_dir: str | Path | None = None,
    report_dir: str | Path | None = None,
    docx_path: str | Path | None = None,
    xlsx_path: str | Path | None = None,
    output_dir: str | Path | None = None,
) -> ValidationReport:
    """Execute independent 5-domain QA audit and persist VALIDATION_REPORT.json & .pdf."""
    if engineering_data is None and db is not None:
        engineering_data = db.get_engineering_data(project_id)

    dpath, xpath = _resolve_report_files(
        project_id=project_id,
        db=db,
        report_dir=report_dir,
        docx_path=docx_path,
        xlsx_path=xlsx_path,
    )

    domain_items = {
        "document": audit_document_domain(
            project_id=project_id,
            db=db,
            requirements=requirements,
            document_dir=document_dir,
            traceability_path=traceability_path,
        ),
        "calculation": audit_calculation_domain(engineering_data=engineering_data),
        "cad": audit_cad_domain(engineering_data=engineering_data, cad_dir=cad_dir),
        "simulation": audit_simulation_domain(sim_dir=sim_dir),
        "report": audit_report_domain(
            engineering_data=engineering_data,
            docx_path=dpath,
            xlsx_path=xpath,
        ),
    }

    domains = {dname: _summarize_domain(dname, items) for dname, items in domain_items.items()}
    total_checks = sum(d.total_checks for d in domains.values())
    passed_checks = sum(d.passed_checks for d in domains.values())
    failed_checks = sum(d.failed_checks for d in domains.values())
    overall_passed = all(d.passed for d in domains.values())

    report_id = f"val_{uuid.uuid4().hex[:10]}"
    report = ValidationReport(
        project_id=project_id,
        report_id=report_id,
        validated_at=datetime.now().isoformat(timespec="seconds"),
        overall_passed=overall_passed,
        total_checks=total_checks,
        passed_checks=passed_checks,
        failed_checks=failed_checks,
        domains=domains,
    )
    report.summary_markdown = _build_summary_markdown(report)

    report_dict = report.model_dump()
    json_bytes = json.dumps(report_dict, ensure_ascii=False, indent=2).encode("utf-8")
    pdf_bytes = generate_validation_pdf(report)

    if output_dir is not None:
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        (out_path / "VALIDATION_REPORT.json").write_bytes(json_bytes)
        (out_path / "VALIDATION_REPORT.pdf").write_bytes(pdf_bytes)

    if file_manager is not None:
        file_manager.save_generated_bytes(
            project_id,
            "validation",
            "VALIDATION_REPORT.json",
            json_bytes,
            metadata={"report_id": report_id, "overall_passed": overall_passed},
        )
        file_manager.save_generated_bytes(
            project_id,
            "validation",
            "VALIDATION_REPORT.pdf",
            pdf_bytes,
            metadata={"report_id": report_id, "overall_passed": overall_passed},
        )

    if db is not None:
        db.save_validation_report(project_id, report_id, overall_passed, report_dict)

    return report
