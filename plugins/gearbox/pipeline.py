"""Full 19-module two-stage cylindrical gear reducer calculation pipeline."""
from __future__ import annotations

from typing import Any

from core.calculation_engine.framework import CalculationModule, ModuleRegistry, utc_now_iso
from plugins.gearbox.bearings import BearingLifeModule, BearingSelectionModule
from plugins.gearbox.cad_spec import build_gearbox_cad_spec
from plugins.gearbox.gears import (
    BendingFatigueModule,
    ContactFatigueModule,
    GearGeometryModule,
    GearMaterialModule,
)
from plugins.gearbox.housing_lubrication import (
    HousingDesignModule,
    LubricationSealingModule,
)
from plugins.gearbox.keys_couplings import CouplingSelectionModule, FlatKeysModule
from plugins.gearbox.motor_drive import (
    MotorSelectionModule,
    RatioAllocationModule,
    ShaftPowersModule,
    ShaftSpeedsModule,
    ShaftTorquesModule,
    TotalRatioModule,
)
from plugins.gearbox.shafts import (
    ShaftDesignModule,
    ShaftLoadsPlotsModule,
    ShaftStrengthModule,
)
from plugins.gearbox.standards import resolve_standard
from plugins.gearbox.verifier import verify_gearbox_store
from shared.schemas import EngineeringDataStore


GEARBOX_MODULES: list[CalculationModule] = [
    MotorSelectionModule(),
    TotalRatioModule(),
    RatioAllocationModule(),
    ShaftPowersModule(),
    ShaftSpeedsModule(),
    ShaftTorquesModule(),
    GearMaterialModule(),
    GearGeometryModule(),
    ContactFatigueModule(),
    BendingFatigueModule(),
    ShaftDesignModule(),
    ShaftLoadsPlotsModule(),
    ShaftStrengthModule(),
    BearingSelectionModule(),
    BearingLifeModule(),
    FlatKeysModule(),
    CouplingSelectionModule(),
    HousingDesignModule(),
    LubricationSealingModule(),
]


def register_gearbox_modules(registry: ModuleRegistry) -> None:
    """Register all 19 gearbox CalculationModules into a ModuleRegistry."""
    for mod in GEARBOX_MODULES:
        registry.register(mod)


def run_gearbox_pipeline(
    inputs: dict[str, Any],
    *,
    project_id: str = "gearbox_run",
    output_dir: str | None = None,
    standard: str | None = None,
) -> EngineeringDataStore:
    """Execute all 19 gearbox modules, build CAD spec, and run cross-verifier."""
    std = resolve_standard(standard or inputs.get("standard"))
    data_origin = str(inputs.get("data_origin", "COMPUTED"))

    store = EngineeringDataStore(
        project_id=project_id,
        discipline="gearbox",
        version=1,
        standard_reference=std.display_name,
        data_origin=data_origin,
        inputs=dict(inputs),
        updated_at=utc_now_iso(),
    )

    context = {"output_dir": output_dir} if output_dir else {}
    for mod in GEARBOX_MODULES:
        mod.execute(store, context=context)

    store.cad_spec = build_gearbox_cad_spec(store)
    store.verification = verify_gearbox_store(store)
    store.updated_at = utc_now_iso()
    return store
