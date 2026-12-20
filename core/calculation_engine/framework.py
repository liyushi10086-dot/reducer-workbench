"""Core calculation engine framework enforcing traceable engineering steps."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any

from shared.schemas import (
    CalculationModuleResult,
    CalculationStep,
    EngineeringDataStore,
)


class CalculationValidationError(ValueError):
    """Raised when a CalculationStep or module violates traceability rules."""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def build_step(
    *,
    step_id: str,
    name: str,
    inputs: dict[str, Any],
    units: dict[str, str],
    sources: dict[str, str],
    formula: str,
    intermediate_results: dict[str, Any],
    final_result: dict[str, Any],
    accuracy_note: str,
    applicability_conditions: list[str],
    verification_method: str,
    passed: bool = True,
    warnings: list[str] | None = None,
) -> CalculationStep:
    """Construct and validate a fully-traceable CalculationStep."""
    if not step_id or not step_id.strip():
        raise CalculationValidationError("step_id must be non-empty")
    if not name or not name.strip():
        raise CalculationValidationError("name must be non-empty")
    if not formula or not formula.strip():
        raise CalculationValidationError(f"Step '{step_id}' must specify a formula")
    if not accuracy_note or not accuracy_note.strip():
        raise CalculationValidationError(f"Step '{step_id}' must specify an accuracy_note")
    if not applicability_conditions:
        raise CalculationValidationError(
            f"Step '{step_id}' must specify at least one applicability_condition"
        )
    if not verification_method or not verification_method.strip():
        raise CalculationValidationError(
            f"Step '{step_id}' must specify a verification_method"
        )
    if not isinstance(inputs, dict):
        raise CalculationValidationError(f"Step '{step_id}' inputs must be a dict")
    if not isinstance(units, dict) or not units:
        raise CalculationValidationError(f"Step '{step_id}' must record units")
    if not isinstance(sources, dict) or not sources:
        raise CalculationValidationError(f"Step '{step_id}' must record sources")
    if not isinstance(final_result, dict) or not final_result:
        raise CalculationValidationError(f"Step '{step_id}' must record final_result")

    return CalculationStep(
        step_id=step_id,
        name=name,
        inputs=inputs,
        units=units,
        sources=sources,
        formula=formula,
        intermediate_results=intermediate_results,
        final_result=final_result,
        accuracy_note=accuracy_note,
        applicability_conditions=applicability_conditions,
        verification_method=verification_method,
        passed=bool(passed),
        warnings=list(warnings or []),
    )


class CalculationModule(ABC):
    """Abstract base class for all deterministic engineering calculation modules."""

    module_id: str = ""
    module_name: str = ""
    discipline: str = ""
    standard_reference: str = ""

    @abstractmethod
    def compute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> tuple[list[CalculationStep], dict[str, Any], list[str]]:
        """Execute module calculations.

        Returns:
            (steps, summary_dict, plot_paths)
        """

    def execute(
        self,
        store: EngineeringDataStore,
        context: dict[str, Any] | None = None,
    ) -> CalculationModuleResult:
        """Run the module, validate every step, and return CalculationModuleResult."""
        if not self.module_id or not self.module_name or not self.discipline:
            raise CalculationValidationError(
                f"Module {self.__class__.__name__} must define module_id, module_name, and discipline"
            )

        errors: list[str] = []
        steps: list[CalculationStep] = []
        summary: dict[str, Any] = {}
        plots: list[str] = []

        try:
            steps, summary, plots = self.compute(store, context=context)
            if not steps:
                raise CalculationValidationError(
                    f"Module '{self.module_id}' produced zero CalculationSteps"
                )
            for idx, step in enumerate(steps):
                self._validate_step(step, idx)
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")

        all_passed = (not errors) and all(s.passed for s in steps)
        std_ref = store.standard_reference or self.standard_reference

        result = CalculationModuleResult(
            module_id=self.module_id,
            module_name=self.module_name,
            discipline=self.discipline,
            standard_reference=std_ref,
            data_origin=store.data_origin,
            steps=steps,
            summary=summary,
            plots=plots,
            passed=all_passed,
            errors=errors,
            computed_at=utc_now_iso(),
        )
        store.modules[self.module_id] = result
        store.updated_at = utc_now_iso()
        return result

    @staticmethod
    def _validate_step(step: CalculationStep, index: int) -> None:
        if not isinstance(step, CalculationStep):
            raise CalculationValidationError(
                f"Step at index {index} is not a CalculationStep instance"
            )
        if not step.formula.strip():
            raise CalculationValidationError(f"Step '{step.step_id}' has empty formula")
        if not step.units:
            raise CalculationValidationError(f"Step '{step.step_id}' has empty units")
        if not step.sources:
            raise CalculationValidationError(f"Step '{step.step_id}' has empty sources")
        if not step.final_result:
            raise CalculationValidationError(f"Step '{step.step_id}' has empty final_result")
        if not step.accuracy_note.strip():
            raise CalculationValidationError(f"Step '{step.step_id}' has empty accuracy_note")
        if not step.applicability_conditions:
            raise CalculationValidationError(
                f"Step '{step.step_id}' has empty applicability_conditions"
            )
        if not step.verification_method.strip():
            raise CalculationValidationError(
                f"Step '{step.step_id}' has empty verification_method"
            )


class ModuleRegistry:
    """Registry of CalculationModule instances keyed by (discipline, module_id)."""

    def __init__(self) -> None:
        self._modules: dict[tuple[str, str], CalculationModule] = {}

    def register(self, module: CalculationModule) -> None:
        key = (module.discipline, module.module_id)
        self._modules[key] = module

    def get(self, discipline: str, module_id: str) -> CalculationModule:
        key = (discipline, module_id)
        if key not in self._modules:
            raise KeyError(f"CalculationModule not found: {key}")
        return self._modules[key]

    def list_modules(self, discipline: str | None = None) -> list[CalculationModule]:
        if discipline is None:
            return list(self._modules.values())
        return [m for (d, _), m in self._modules.items() if d == discipline]

    def has(self, discipline: str, module_id: str) -> bool:
        return (discipline, module_id) in self._modules
