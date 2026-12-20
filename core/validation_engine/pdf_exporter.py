"""PDF exporter for ValidationReport using registered Windows Chinese TTF font."""
from __future__ import annotations

import io
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.report_engine.fonts import ensure_chinese_font
from shared.schemas import ValidationReport


def generate_validation_pdf(report: ValidationReport) -> bytes:
    """Render ValidationReport to a PDF byte stream with Chinese TTF font support."""
    font_name = ensure_chinese_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Validation Report - {report.project_id}",
    )

    base = getSampleStyleSheet()
    st_title = ParagraphStyle(
        "VTitle", parent=base["Title"], fontName=font_name, fontSize=16, leading=22,
        alignment=1, textColor=colors.HexColor("#1B365D"), spaceAfter=6,
    )
    st_sub = ParagraphStyle(
        "VSub", parent=base["Normal"], fontName=font_name, fontSize=9.5, leading=13,
        alignment=1, textColor=colors.HexColor("#445566"), spaceAfter=12,
    )
    st_h2 = ParagraphStyle(
        "VH2", parent=base["Heading2"], fontName=font_name, fontSize=12, leading=16,
        textColor=colors.HexColor("#1B365D"), spaceBefore=10, spaceAfter=4,
    )
    st_cell = ParagraphStyle(
        "VCell", parent=base["Normal"], fontName=font_name, fontSize=8.0, leading=10.5,
    )

    status_text = "PASS (通过)" if report.overall_passed else "FAIL (未通过)"
    story: list[Any] = [
        Paragraph("AutoLab Studio 独立质量验证报告 (VALIDATION REPORT)", st_title),
        Paragraph(
            f"项目: {report.project_id} | 报告ID: {report.report_id} | 时间: {report.validated_at} | "
            f"总结果: {status_text} ({report.passed_checks}/{report.total_checks})",
            st_sub,
        ),
    ]

    # Domain summary table
    sum_rows = [["验证域 (Domain)", "状态", "通过 / 总数", "失败数", "告警数"]]
    for dname, dsum in report.domains.items():
        sum_rows.append([
            dname.upper(),
            "PASS" if dsum.passed else "FAIL",
            f"{dsum.passed_checks} / {dsum.total_checks}",
            str(dsum.failed_checks),
            str(dsum.warning_checks),
        ])
    t_sum = Table(
        [[Paragraph(str(c), st_cell) for c in r] for r in sum_rows],
        colWidths=[42 * mm, 26 * mm, 36 * mm, 28 * mm, 28 * mm],
        repeatRows=1,
    )
    t_sum.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF5")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#8899AA")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_sum)
    story.append(Spacer(1, 6 * mm))

    # Per-domain check items
    for dname, dsum in report.domains.items():
        d_status = "PASS" if dsum.passed else "FAIL"
        story.append(Paragraph(f"{dname.upper()} 域校核明细 ({d_status})", st_h2))
        rows = [["ID", "校核项目", "结果", "说明"]]
        for item in dsum.items:
            msg_safe = str(item.message).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            name_safe = str(item.name).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            rows.append([
                item.check_id,
                name_safe,
                "PASS" if item.passed else "FAIL",
                msg_safe,
            ])
        tbl = Table(
            [[Paragraph(str(c), st_cell) for c in r] for r in rows],
            colWidths=[20 * mm, 55 * mm, 18 * mm, 75 * mm],
            repeatRows=1,
        )
        tbl.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF5")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#8899AA")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(tbl)
        story.append(Spacer(1, 4 * mm))

    doc.build(story)
    return buf.getvalue()
