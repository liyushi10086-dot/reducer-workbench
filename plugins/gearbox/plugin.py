"""Gearbox EngineeringPlugin implementation."""
from __future__ import annotations

from typing import Any

from plugins.base import EngineeringPlugin
from plugins.gearbox.pipeline import run_gearbox_pipeline
from plugins.gearbox.standards import STANDARD_GB, STANDARD_ISO
from shared.schemas import EngineeringDataStore


class GearboxPlugin(EngineeringPlugin):
    plugin_id = "gearbox"
    name = "Two-Stage Cylindrical Gear Reducer"
    discipline = "gearbox"
    description = (
        "Full 19-module deterministic design & verification plugin for two-stage "
        "cylindrical spur/helical gearboxes (motor, ratios, gears, shafts, bearings, "
        "keys, couplings, housing, lubrication, CAD spec, and cross-verifier)."
    )
    version = "1.0.0"
    supported_standards = [STANDARD_GB, STANDARD_ISO]
    parameter_schema = {
        "type": "object",
        "properties": {
            "belt_force_N": {"type": "number", "unit": "N", "description": "Conveyor belt tangential pull force"},
            "belt_speed_ms": {"type": "number", "unit": "m/s", "description": "Conveyor belt linear speed"},
            "drum_diameter_mm": {"type": "number", "unit": "mm", "description": "Conveyor drive drum diameter"},
            "power_kw": {"type": "number", "unit": "kW", "description": "Direct output power (if not belt conveyor)"},
            "output_speed_rpm": {"type": "number", "unit": "rpm", "description": "Direct output shaft speed"},
            "service_life_h": {"type": "number", "unit": "h", "default": 15000.0},
            "gear_type": {"type": "string", "enum": ["helical", "spur"], "default": "helical"},
            "helix_angle_deg": {"type": "number", "unit": "deg", "default": 12.0},
            "i1_override": {"type": "number", "unit": "-", "description": "Optional explicit high-speed stage ratio"},
            "pinion_material": {"type": "string", "default": "40Cr_调质"},
            "gear_material": {"type": "string", "default": "45钢_正火"},
            "shaft_material": {"type": "string", "default": "45钢_调质"},
        },
    }

    def run(
        self,
        inputs: dict[str, Any],
        *,
        project_id: str = "gearbox_run",
        output_dir: str | None = None,
        standard: str | None = None,
    ) -> EngineeringDataStore:
        return run_gearbox_pipeline(
            inputs,
            project_id=project_id,
            output_dir=output_dir,
            standard=standard,
        )
