"""Deterministic physical unit system for AutoLab Studio."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class UnitConversionError(ValueError):
    """Raised when unit dimensions are incompatible or unknown."""


# (dimension, scale_to_si_base, offset)
_UNIT_TABLE: dict[str, tuple[str, float, float]] = {
    # Length (base: m)
    "m": ("length", 1.0, 0.0),
    "mm": ("length", 1e-3, 0.0),
    "cm": ("length", 1e-2, 0.0),
    "um": ("length", 1e-6, 0.0),
    "μm": ("length", 1e-6, 0.0),
    "km": ("length", 1e3, 0.0),
    # Force (base: N)
    "N": ("force", 1.0, 0.0),
    "kN": ("force", 1e3, 0.0),
    "MN": ("force", 1e6, 0.0),
    # Torque / Moment (base: N·m)
    "N·m": ("torque", 1.0, 0.0),
    "N*m": ("torque", 1.0, 0.0),
    "Nm": ("torque", 1.0, 0.0),
    "N·mm": ("torque", 1e-3, 0.0),
    "N*mm": ("torque", 1e-3, 0.0),
    "Nmm": ("torque", 1e-3, 0.0),
    "kN·m": ("torque", 1e3, 0.0),
    "kNm": ("torque", 1e3, 0.0),
    # Stress / Pressure (base: Pa)
    "Pa": ("stress", 1.0, 0.0),
    "kPa": ("stress", 1e3, 0.0),
    "MPa": ("stress", 1e6, 0.0),
    "GPa": ("stress", 1e9, 0.0),
    "N/mm2": ("stress", 1e6, 0.0),
    "N/mm^2": ("stress", 1e6, 0.0),
    # Power (base: W)
    "W": ("power", 1.0, 0.0),
    "kW": ("power", 1e3, 0.0),
    "MW": ("power", 1e6, 0.0),
    # Angular speed (base: rad/s)
    "rad/s": ("angular_speed", 1.0, 0.0),
    "rpm": ("angular_speed", 3.141592653589793 / 30.0, 0.0),
    "r/min": ("angular_speed", 3.141592653589793 / 30.0, 0.0),
    # Linear speed (base: m/s)
    "m/s": ("linear_speed", 1.0, 0.0),
    "mm/s": ("linear_speed", 1e-3, 0.0),
    # Angle (base: rad)
    "rad": ("angle", 1.0, 0.0),
    "deg": ("angle", 3.141592653589793 / 180.0, 0.0),
    "°": ("angle", 3.141592653589793 / 180.0, 0.0),
    # Time (base: s)
    "s": ("time", 1.0, 0.0),
    "min": ("time", 60.0, 0.0),
    "h": ("time", 3600.0, 0.0),
    "hr": ("time", 3600.0, 0.0),
    # Temperature (base: K)
    "K": ("temperature", 1.0, 0.0),
    "C": ("temperature", 1.0, 273.15),
    "°C": ("temperature", 1.0, 273.15),
    # Dimensionless
    "-": ("dimensionless", 1.0, 0.0),
    "1": ("dimensionless", 1.0, 0.0),
    "%": ("dimensionless", 0.01, 0.0),
}


def normalize_unit(unit: str) -> str:
    u = unit.strip()
    if u in _UNIT_TABLE:
        return u
    raise UnitConversionError(f"Unknown unit: '{unit}'")


def get_dimension(unit: str) -> str:
    u = normalize_unit(unit)
    return _UNIT_TABLE[u][0]


def convert_unit(value: float, from_unit: str, to_unit: str) -> float:
    u1 = normalize_unit(from_unit)
    u2 = normalize_unit(to_unit)
    if u1 == u2:
        return float(value)
    dim1, scale1, off1 = _UNIT_TABLE[u1]
    dim2, scale2, off2 = _UNIT_TABLE[u2]
    if dim1 != dim2:
        raise UnitConversionError(
            f"Incompatible unit dimensions: '{from_unit}' ({dim1}) -> '{to_unit}' ({dim2})"
        )
    si_val = float(value) * scale1 + off1
    return (si_val - off2) / scale2


class Quantity(BaseModel):
    value: float
    unit: str
    source: str = Field(default="computed", description="Origin of this quantity")
    note: str = ""

    def to(self, target_unit: str) -> "Quantity":
        converted = convert_unit(self.value, self.unit, target_unit)
        return Quantity(
            value=converted,
            unit=target_unit,
            source=self.source,
            note=self.note,
        )
