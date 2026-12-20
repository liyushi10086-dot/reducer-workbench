"""Drawing engine package for GB/T 2D CAD generation and drafting backends."""
from core.drawing_engine.drawing_generator import (
    CAD_LAYERS,
    build_drawing_review_checklist,
    extract_gearbox_spec,
    generate_all_gearbox_drawings,
    generate_gearbox_assembly_drawing,
    generate_housing_base_drawing,
    generate_low_speed_gear_drawing,
    generate_low_speed_shaft_drawing,
)
from core.drawing_engine.freecad_techdraw_backend import FreeCADTechDrawBackend
from core.drawing_engine.nx_drafting_backend import NXDraftingBackend

__all__ = [
    "CAD_LAYERS",
    "FreeCADTechDrawBackend",
    "NXDraftingBackend",
    "build_drawing_review_checklist",
    "extract_gearbox_spec",
    "generate_all_gearbox_drawings",
    "generate_gearbox_assembly_drawing",
    "generate_housing_base_drawing",
    "generate_low_speed_gear_drawing",
    "generate_low_speed_shaft_drawing",
]
