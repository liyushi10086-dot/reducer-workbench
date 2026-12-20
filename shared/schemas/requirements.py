"""Document intelligence & requirement traceability schemas."""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class ExtractedParameter(BaseModel):
    name: str
    symbol: str = ""
    value: float | str | None = None
    unit: str = ""
    source_file: str
    location: str = ""
    raw_excerpt: str = ""
    confidence: float = 1.0
    needs_confirmation: bool = False


class RequirementItem(BaseModel):
    req_id: str
    category: str  # design_requirement | experiment_step | deliverable | grading_criterion | formula_or_image
    title: str
    detail: str
    source_file: str
    location: str = ""
    needs_confirmation: bool = False


class MissingInfoItem(BaseModel):
    param_name: str
    reason: str
    severity: str = "blocking"  # blocking | warning
    suggested_prompt: str = ""


class ProjectRequirements(BaseModel):
    project_id: str
    analyzed_at: str
    discipline: str
    documents_analyzed: list[str] = Field(default_factory=list)
    parameters: list[ExtractedParameter] = Field(default_factory=list)
    design_requirements: list[RequirementItem] = Field(default_factory=list)
    experiment_steps: list[RequirementItem] = Field(default_factory=list)
    deliverables: list[RequirementItem] = Field(default_factory=list)
    grading_criteria: list[RequirementItem] = Field(default_factory=list)
    unrecognized_items: list[RequirementItem] = Field(default_factory=list)
    missing_information: list[MissingInfoItem] = Field(default_factory=list)
    tables_extracted: int = 0
    images_extracted: int = 0
    formulas_detected: int = 0
    summary_markdown: str = ""


class RequirementTraceability(BaseModel):
    project_id: str
    generated_at: str
    entries: list[dict[str, Any]] = Field(default_factory=list)
