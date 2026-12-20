"""Independent Quality Validation schemas."""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class ValidationCheckItem(BaseModel):
    check_id: str
    domain: str  # document | calculation | cad | simulation | report
    name: str
    passed: bool
    severity: str = "error"  # error | warning | info
    expected: Any = None
    actual: Any = None
    message: str = ""


class ValidationDomainSummary(BaseModel):
    domain: str
    passed: bool
    total_checks: int
    passed_checks: int
    failed_checks: int
    warning_checks: int
    items: list[ValidationCheckItem] = Field(default_factory=list)


class ValidationReport(BaseModel):
    project_id: str
    report_id: str
    validated_at: str
    overall_passed: bool
    total_checks: int
    passed_checks: int
    failed_checks: int
    domains: dict[str, ValidationDomainSummary] = Field(default_factory=dict)
    summary_markdown: str = ""
