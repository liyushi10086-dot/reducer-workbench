"""Unified engineering calculation schemas."""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class CalculationStep(BaseModel):
    step_id: str
    name: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    units: dict[str, str] = Field(default_factory=dict)
    sources: dict[str, str] = Field(default_factory=dict)
    formula: str
    intermediate_results: dict[str, Any] = Field(default_factory=dict)
    final_result: dict[str, Any] = Field(default_factory=dict)
    accuracy_note: str = ""
    applicability_conditions: list[str] = Field(default_factory=list)
    verification_method: str = ""
    passed: bool = True
    warnings: list[str] = Field(default_factory=list)


class CalculationModuleResult(BaseModel):
    module_id: str
    module_name: str
    discipline: str
    standard_reference: str
    data_origin: str = "COMPUTED"
    steps: list[CalculationStep] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)
    plots: list[str] = Field(default_factory=list)
    passed: bool = True
    errors: list[str] = Field(default_factory=list)
    computed_at: str = ""


class EngineeringDataStore(BaseModel):
    project_id: str
    discipline: str
    version: int = 1
    standard_reference: str = ""
    data_origin: str = "COMPUTED"
    inputs: dict[str, Any] = Field(default_factory=dict)
    modules: dict[str, CalculationModuleResult] = Field(default_factory=dict)
    cad_spec: dict[str, Any] = Field(default_factory=dict)
    verification: dict[str, Any] = Field(default_factory=dict)
    updated_at: str = ""
