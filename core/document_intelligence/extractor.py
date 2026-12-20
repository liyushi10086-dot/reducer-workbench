"""Bilingual engineering requirement & parameter extractor with provenance tracking."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from backend.storage.file_manager import FileManager
from core.document_intelligence.parsers import ParsedDocument, TextBlock, parse_document
from shared.schemas import (
    DocumentRecord,
    ExtractedParameter,
    MissingInfoItem,
    ProjectRequirements,
    RequirementItem,
    RequirementTraceability,
)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass(frozen=True)
class _NumericParamSpec:
    name: str
    symbol: str
    canonical_unit: str
    patterns: tuple[re.Pattern[str], ...]
    unit_converter: Callable[[float, str], float]


def _scale_force(val: float, unit: str) -> float:
    return val * 1000.0 if unit.lower() == "kn" else val


def _scale_speed(val: float, unit: str) -> float:
    return val / 1000.0 if unit.lower() == "mm/s" else val


def _scale_length_mm(val: float, unit: str) -> float:
    return val * 1000.0 if unit.lower() == "m" else val


def _scale_power_kw(val: float, unit: str) -> float:
    return val / 1000.0 if unit.lower() == "w" else val


def _identity(val: float, unit: str) -> float:
    return val


_NUMERIC_SPECS: tuple[_NumericParamSpec, ...] = (
    _NumericParamSpec(
        name="belt_force_N",
        symbol="F",
        canonical_unit="N",
        patterns=(
            re.compile(
                r"(?:运输带(?:工作)?拉力|带式输送机拉力|皮带拉力|工作拉力|牵引力|圆周力|belt\s*force|pull\s*force)\s*(?:[F])?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(kN|N)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bF\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(kN|N)\b", re.IGNORECASE),
        ),
        unit_converter=_scale_force,
    ),
    _NumericParamSpec(
        name="belt_speed_ms",
        symbol="v",
        canonical_unit="m/s",
        patterns=(
            re.compile(
                r"(?:运输带速度|带速|皮带速度|工作带速|belt\s*speed)\s*(?:[v])?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(m/s|mm/s)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bv\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(m/s|mm/s)\b", re.IGNORECASE),
        ),
        unit_converter=_scale_speed,
    ),
    _NumericParamSpec(
        name="drum_diameter_mm",
        symbol="D",
        canonical_unit="mm",
        patterns=(
            re.compile(
                r"(?:滚筒直径|卷筒直径|驱动滚筒直径|drum\s*diameter)\s*(?:[D])?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(mm|m)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bD\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(mm|m)\b", re.IGNORECASE),
        ),
        unit_converter=_scale_length_mm,
    ),
    _NumericParamSpec(
        name="power_kw",
        symbol="P",
        canonical_unit="kW",
        patterns=(
            re.compile(
                r"(?:电机功率|输入功率|所需功率|额定功率|motor\s*power|input\s*power|power)\s*(?:[P])?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(kW|W)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bP\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(kW|W)\b", re.IGNORECASE),
        ),
        unit_converter=_scale_power_kw,
    ),
    _NumericParamSpec(
        name="input_speed_rpm",
        symbol="n",
        canonical_unit="rpm",
        patterns=(
            re.compile(
                r"(?:输入转速|电机转速|高速轴转速|满载转速|input\s*speed|motor\s*speed)\s*(?:n[01]?)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(rpm|r/min)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bn[01]?\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(rpm|r/min)\b", re.IGNORECASE),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="total_ratio",
        symbol="i",
        canonical_unit="-",
        patterns=(
            re.compile(
                r"(?:总传动比|total\s*(?:gear\s*)?ratio|transmission\s*ratio)\s*(?:i(?:_?(?:total|总))?)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bi_(?:total|总)\s*[:：=]\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="stage_ratio_1",
        symbol="i1",
        canonical_unit="-",
        patterns=(
            re.compile(r"(?:高速级传动比|第一级传动比|stage\s*1\s*ratio)\s*(?:i_?1)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
            re.compile(r"\bi_?1\s*[:：=]\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="stage_ratio_2",
        symbol="i2",
        canonical_unit="-",
        patterns=(
            re.compile(r"(?:低速级传动比|第二级传动比|stage\s*2\s*ratio)\s*(?:i_?2)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
            re.compile(r"\bi_?2\s*[:：=]\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="service_life_h",
        symbol="L_h",
        canonical_unit="h",
        patterns=(
            re.compile(
                r"(?:使用寿命|设计寿命|工作寿命|预期寿命|service\s*life|design\s*life)\s*(?:L_?h)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(小时|h|hr|hours?)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bL_?h\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(小时|h|hr|hours?)?\b", re.IGNORECASE),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="working_hours_per_year",
        symbol="h/a",
        canonical_unit="h/a",
        patterns=(
            re.compile(
                r"(?:年工作时间|每年工作|working\s*hours\s*(?:per\s*year|/year))\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(小时|h|hr|hours?)?(?:/年|/a|/year)?",
                re.IGNORECASE,
            ),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="module_mm",
        symbol="m",
        canonical_unit="mm",
        patterns=(
            re.compile(
                r"(?:模数|法面模数|端面模数|module)\s*(?:m[nt]?)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(mm)?\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bm_?[nt]?\s*[:：=]\s*(\d+(?:\.\d+)?)\s*(mm)?\b", re.IGNORECASE),
        ),
        unit_converter=_identity,
    ),
    _NumericParamSpec(
        name="center_distance_mm",
        symbol="a",
        canonical_unit="mm",
        patterns=(
            re.compile(
                r"(?:中心距|center\s*distance)\s*(?:a)?\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(mm|m)?\b",
                re.IGNORECASE,
            ),
        ),
        unit_converter=_scale_length_mm,
    ),
)

_CATEGORICAL_SPECS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "load_condition",
        re.compile(
            r"(?:载荷性质|工作载荷|工况|load\s*condition)\s*[:：=]?\s*(平稳|轻微冲击|中等冲击|剧烈冲击|smooth|light\s*shock|moderate\s*shock|heavy\s*shock)|\b(平稳|轻微冲击|中等冲击|剧烈冲击)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "gear_type",
        re.compile(
            r"(?:齿轮类型|齿形|gear\s*type)\s*[:：=]?\s*(斜齿(?:圆柱齿轮)?|直齿(?:圆柱齿轮)?|helical|spur)|\b(斜齿圆柱齿轮|直齿圆柱齿轮|斜齿|直齿|helical|spur)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "shifts",
        re.compile(
            r"(?:工作班制|班制|shifts?)\s*[:：=]?\s*(单班制|两班制|三班制|\d+\s*班|\d+\s*shifts?)|((?:单|两|三)班制)",
            re.IGNORECASE,
        ),
    ),
)

_SECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "grading_criterion",
        re.compile(r"(?:评分|考核|成绩|评分标准|grading|rubric|evaluation|score)", re.IGNORECASE),
    ),
    (
        "design_requirement",
        re.compile(r"(?:设计要求|技术要求|设计任务|工况要求|design\s*requirement|specification|constraint)", re.IGNORECASE),
    ),
    (
        "experiment_step",
        re.compile(r"(?:设计步骤|实验步骤|任务步骤|实施步骤|procedure|workflow|step\s*\d+)", re.IGNORECASE),
    ),
    (
        "deliverable",
        re.compile(r"(?:提交|交付|装配图|零件图|设计说明书|计算书|三维模型|deliverable|drawing|report|step\s*file)", re.IGNORECASE),
    ),
)

_FORMULA_HINT_RE = re.compile(r"(?:公式|见附图|formula|equation\s*\(\d+\))", re.IGNORECASE)


def _extract_from_text_block(
    source_file: str,
    block: TextBlock,
    params: dict[str, ExtractedParameter],
    req_lists: dict[str, list[RequirementItem]],
    unrecognized: list[RequirementItem],
    traceability: list[dict[str, Any]],
    req_counter: list[int],
) -> int:
    """Extract parameters, requirements, and OCR/formula warnings from one TextBlock."""
    formulas_found = 0
    text = block.text
    needs_conf = block.is_ocr and block.confidence < 0.75

    if needs_conf:
        req_counter[0] += 1
        unrecognized.append(
            RequirementItem(
                req_id=f"REQ_{req_counter[0]:03d}",
                category="formula_or_image",
                title="Low-confidence OCR text block",
                detail=f"OCR confidence {block.confidence:.2f} < 0.75: {text[:120]}",
                source_file=source_file,
                location=block.location,
                needs_confirmation=True,
            )
        )

    for spec in _NUMERIC_SPECS:
        if spec.name in params:
            continue
        for pat in spec.patterns:
            m = pat.search(text)
            if m:
                raw_val = float(m.group(1))
                unit = m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else spec.canonical_unit
                norm_val = spec.unit_converter(raw_val, unit)
                excerpt = m.group(0).strip()
                ep = ExtractedParameter(
                    name=spec.name,
                    symbol=spec.symbol,
                    value=round(norm_val, 6),
                    unit=spec.canonical_unit,
                    source_file=source_file,
                    location=block.location,
                    raw_excerpt=excerpt,
                    confidence=round(block.confidence, 4),
                    needs_confirmation=needs_conf,
                )
                params[spec.name] = ep
                traceability.append(ep.model_dump())
                break

    for cat_name, pat in _CATEGORICAL_SPECS:
        if cat_name in params:
            continue
        m = pat.search(text)
        if m:
            val = next((g for g in m.groups() if g), "").strip()
            if val:
                ep = ExtractedParameter(
                    name=cat_name,
                    symbol="",
                    value=val,
                    unit="",
                    source_file=source_file,
                    location=block.location,
                    raw_excerpt=m.group(0).strip(),
                    confidence=round(block.confidence, 4),
                    needs_confirmation=needs_conf,
                )
                params[cat_name] = ep
                traceability.append(ep.model_dump())

    for line in text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if _FORMULA_HINT_RE.search(clean):
            formulas_found += 1
            req_counter[0] += 1
            unrecognized.append(
                RequirementItem(
                    req_id=f"REQ_{req_counter[0]:03d}",
                    category="formula_or_image",
                    title="Formula or figure reference detected",
                    detail=clean[:200],
                    source_file=source_file,
                    location=block.location,
                    needs_confirmation=True,
                )
            )
        for category, pat in _SECTION_RULES:
            if pat.search(clean):
                req_counter[0] += 1
                req_lists[category].append(
                    RequirementItem(
                        req_id=f"REQ_{req_counter[0]:03d}",
                        category=category,
                        title=clean[:60],
                        detail=clean,
                        source_file=source_file,
                        location=block.location,
                        needs_confirmation=needs_conf,
                    )
                )
                break

    return formulas_found


def _check_missing_gearbox_params(params: dict[str, ExtractedParameter]) -> list[MissingInfoItem]:
    """Verify required gearbox inputs without ever inventing missing values."""
    missing: list[MissingInfoItem] = []
    belt_set = ("belt_force_N", "belt_speed_ms", "drum_diameter_mm")
    motor_set = ("power_kw", "input_speed_rpm", "total_ratio")

    has_belt_set = all(k in params for k in belt_set)
    has_motor_set = all(k in params for k in motor_set)

    if not has_belt_set and not has_motor_set:
        missing_belt = [k for k in belt_set if k not in params]
        missing_motor = [k for k in motor_set if k not in params]
        for k in missing_belt:
            missing.append(
                MissingInfoItem(
                    param_name=k,
                    reason=(
                        f"Missing '{k}' (required for belt-drive input set {belt_set}; "
                        f"alternative motor-input set also incomplete: missing {missing_motor})."
                    ),
                    severity="blocking",
                    suggested_prompt=f"Please provide {k} from the assignment specification.",
                )
            )

    if "service_life_h" not in params:
        missing.append(
            MissingInfoItem(
                param_name="service_life_h",
                reason="Missing 'service_life_h' (L_h in hours) required for gear fatigue life calculation.",
                severity="blocking",
                suggested_prompt="Please provide the required gearbox service life L_h (in hours).",
            )
        )

    return missing


def _render_analysis_markdown(req: ProjectRequirements) -> str:
    lines = [
        f"# Document Analysis Report ({req.project_id})",
        "",
        f"- **Discipline**: {req.discipline}",
        f"- **Analyzed At**: {req.analyzed_at}",
        f"- **Documents Analyzed**: {', '.join(req.documents_analyzed) or 'None'}",
        f"- **Tables Extracted**: {req.tables_extracted}",
        f"- **Images Extracted**: {req.images_extracted}",
        f"- **Formulas Detected**: {req.formulas_detected}",
        "",
        "## Extracted Parameters",
        "",
        "| Parameter | Symbol | Value | Unit | Source | Location | Confidence |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in req.parameters:
        lines.append(
            f"| {p.name} | {p.symbol} | {p.value} | {p.unit} | {p.source_file} | {p.location} | {p.confidence:.2f} |"
        )
    if not req.parameters:
        lines.append("| (none) | - | - | - | - | - | - |")

    lines.extend(["", "## Missing Information", ""])
    if req.missing_information:
        for m in req.missing_information:
            lines.append(f"- **[{m.severity.upper()}] `{m.param_name}`**: {m.reason}")
    else:
        lines.append("- None (all required parameters extracted).")

    if req.unrecognized_items:
        lines.extend(["", "## Items Requiring Confirmation", ""])
        for u in req.unrecognized_items:
            lines.append(f"- `{u.req_id}` ({u.source_file} @ {u.location}): {u.detail}")

    return "\n".join(lines) + "\n"


def analyze_documents(
    project_id: str,
    discipline: str,
    documents: Sequence[DocumentRecord | Path | str],
    file_manager: FileManager,
) -> ProjectRequirements:
    """Parse uploaded documents, extract parameters with provenance, and persist requirement artifacts."""
    params: dict[str, ExtractedParameter] = {}
    req_lists: dict[str, list[RequirementItem]] = {
        "design_requirement": [],
        "experiment_step": [],
        "deliverable": [],
        "grading_criterion": [],
    }
    unrecognized: list[RequirementItem] = []
    traceability: list[dict[str, Any]] = []
    req_counter = [0]

    docs_analyzed: list[str] = []
    tables_extracted = 0
    images_extracted = 0
    formulas_detected = 0

    for doc in documents:
        if isinstance(doc, DocumentRecord):
            path = Path(doc.stored_path)
            filename = doc.filename
        else:
            path = Path(doc)
            filename = path.name

        parsed: ParsedDocument = parse_document(path, filename=filename)
        docs_analyzed.append(parsed.filename)
        tables_extracted += len(parsed.tables)
        images_extracted += parsed.images_count

        if parsed.images_count > 0:
            req_counter[0] += 1
            unrecognized.append(
                RequirementItem(
                    req_id=f"REQ_{req_counter[0]:03d}",
                    category="formula_or_image",
                    title=f"Embedded images detected ({parsed.images_count})",
                    detail=f"Document contains {parsed.images_count} embedded image(s) or rasterized figure(s); verify no hidden parameters.",
                    source_file=parsed.filename,
                    location="document",
                    needs_confirmation=True,
                )
            )

        for block in parsed.text_blocks:
            formulas_detected += _extract_from_text_block(
                parsed.filename, block, params, req_lists, unrecognized, traceability, req_counter
            )

        for table in parsed.tables:
            row_lines = [" ".join(cell for cell in row if cell) for row in table.rows if any(row)]
            if row_lines:
                table_block = TextBlock(location=table.location, text="\n".join(row_lines), confidence=1.0, is_ocr=False)
                formulas_detected += _extract_from_text_block(
                    parsed.filename, table_block, params, req_lists, unrecognized, traceability, req_counter
                )

    missing_info: list[MissingInfoItem] = []
    if discipline.lower() in {"gearbox", "mechanical", "reducer"}:
        missing_info = _check_missing_gearbox_params(params)

    now = _now()
    requirements = ProjectRequirements(
        project_id=project_id,
        analyzed_at=now,
        discipline=discipline,
        documents_analyzed=docs_analyzed,
        parameters=list(params.values()),
        design_requirements=req_lists["design_requirement"],
        experiment_steps=req_lists["experiment_step"],
        deliverables=req_lists["deliverable"],
        grading_criteria=req_lists["grading_criterion"],
        unrecognized_items=unrecognized,
        missing_information=missing_info,
        tables_extracted=tables_extracted,
        images_extracted=images_extracted,
        formulas_detected=formulas_detected,
    )
    requirements.summary_markdown = _render_analysis_markdown(requirements)

    trace_doc = RequirementTraceability(
        project_id=project_id,
        generated_at=now,
        entries=traceability,
    )

    file_manager.save_generated_bytes(
        project_id,
        "requirements",
        "project_requirements.json",
        requirements.model_dump_json(indent=2).encode("utf-8"),
    )
    file_manager.save_generated_bytes(
        project_id,
        "requirements",
        "requirement_traceability.json",
        trace_doc.model_dump_json(indent=2).encode("utf-8"),
    )
    file_manager.save_generated_bytes(
        project_id,
        "requirements",
        "document_analysis.md",
        requirements.summary_markdown.encode("utf-8"),
    )

    return requirements
