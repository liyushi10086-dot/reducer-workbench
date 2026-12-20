"""Deterministic rule-evaluation primitives for mechanical-drafting-expert."""
from __future__ import annotations

import math
import re
from typing import Any

# Deprecated standard codes that must not appear as active primary standards
DEPRECATED_GB_PATTERNS: tuple[str, ...] = (
    r"GB/T\s*1182-2008",
    r"GB/T\s*1800\.1-2009",
    r"GB/T\s*1800\.2-2009",
    r"GB/T\s*3077-1999",
    r"GB/T\s*131-1993",
    r"GB/T\s*5014-2003",
    r"GB/T\s*5783-2000",
    r"GB/T\s*5783-2016",
    r"GB/T\s*13575\.1-2008",
    r"GB/T\s*283-2007",
    r"GB/T\s*13871\.1-2007",
)

# GB/T 10095.1-2008 / Course Design Table 20-8 center distance tolerance fa (um) for Grade 7
_CENTER_DIST_FA_UM: list[tuple[float, float]] = [
    (50.0, 20.0),
    (80.0, 24.0),
    (125.0, 27.0),
    (200.0, 32.0),
    (315.0, 36.0),
    (500.0, 42.0),
]

# GB/T 1096-2003 keyway depth tolerances (mm) keyed by nominal key width b
_KEY_DEPTH_TOL_MM: dict[int, tuple[float, float]] = {
    4: (0.1, 0.0),
    5: (0.1, 0.0),
    6: (0.1, 0.0),
    8: (0.2, 0.0),
    10: (0.2, 0.0),
    12: (0.2, 0.0),
    14: (0.2, 0.0),
    16: (0.2, 0.0),
    18: (0.2, 0.0),
    20: (0.2, 0.0),
    22: (0.2, 0.0),
    25: (0.2, 0.0),
    28: (0.2, 0.0),
}


def check_bearing_fit_notation(notation: str) -> bool:
    """Rolling bearing fits on assembly drawings must be single-sided (e.g. k6 or H7), never bilateral H7/k6."""
    s = notation.strip()
    if not s or "/" in s:
        return False
    return bool(re.fullmatch(r"(?:φ\d+(?:\.\d+)?\s*)?[a-zA-Z]{1,2}\d{1,2}", s))


def check_gear_shaft_fit_notation(notation: str) -> bool:
    """Gear/coupling-to-shaft fits must be bilateral hole-basis (e.g. H7/r6, H7/k6)."""
    return bool(re.fullmatch(r"(?:φ\d+(?:\.\d+)?\s*)?H\d+/[a-z]{1,2}\d+", notation.strip()))


def lookup_center_distance_tol_mm(a_mm: float) -> float:
    """Return ±fa (mm) for Grade 7 cylindrical gears."""
    for upper, um in _CENTER_DIST_FA_UM:
        if a_mm <= upper:
            return round(um / 1000.0, 4)
    return 0.048


def lookup_keyway_depth_tol(width_mm: int, is_hub: bool) -> tuple[float, float]:
    """Return (upper_dev, lower_dev) in mm per GB/T 1096-2003. Hub d+t2 is positive (+dev, 0); shaft d-t1 is (0, -dev)."""
    mag = _KEY_DEPTH_TOL_MM.get(int(width_mm), (0.2, 0.0))[0]
    return (mag, 0.0) if is_hub else (0.0, -mag)


def has_closed_dimension_chain(segment_lengths: list[dict[str, Any]], has_overall_dim: bool) -> bool:
    """Return True if an invalid closed dimension chain exists (overall dim present with no reference/omitted segment)."""
    if not has_overall_dim:
        return False
    omitted_or_ref = sum(1 for seg in segment_lengths if seg.get("is_reference") or seg.get("omitted"))
    return omitted_or_ref == 0


def check_general_roughness_note(text: str) -> bool:
    """Check upper-right general roughness notation contains an explicit Ra number (never blank √(√))."""
    return bool(re.search(r"(?:其余\s*)?Ra\s*\d+(?:\.\d+)?", text))


def check_datum_aligned_with_dimline(datum_pos: tuple[float, float], dimline_axis: float, is_vertical_dim: bool, tol_mm: float = 0.5) -> bool:
    """GB/T 1182-2018: Center-element datum triangle must align with the corresponding dimension line."""
    coord = datum_pos[0] if is_vertical_dim else datum_pos[1]
    return abs(coord - dimline_axis) <= tol_mm


def check_bom_balloon_coverage(bom_items: list[int], balloon_numbers: list[int]) -> dict[str, Any]:
    """Verify 100% of BOM item numbers appear in assembly drawing balloons."""
    missing = sorted(set(bom_items) - set(balloon_numbers))
    extra = sorted(set(balloon_numbers) - set(bom_items))
    return {"passed": not missing and not extra, "missing": missing, "extra": extra}


def check_leader_crossings(leaders: list[tuple[tuple[float, float], tuple[float, float]]]) -> int:
    """Count crossing balloon leader segments."""
    def ccw(p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]) -> bool:
        return (p3[1] - p1[1]) * (p2[0] - p1[0]) > (p2[1] - p1[1]) * (p3[0] - p1[0])

    crossings = 0
    for i in range(len(leaders)):
        a1, a2 = leaders[i]
        for j in range(i + 1, len(leaders)):
            b1, b2 = leaders[j]
            if min(math.hypot(a1[0] - b1[0], a1[1] - b1[1]), math.hypot(a1[0] - b2[0], a1[1] - b2[1]),
                   math.hypot(a2[0] - b1[0], a2[1] - b1[1]), math.hypot(a2[0] - b2[0], a2[1] - b2[1])) < 1e-3:
                continue
            if ccw(a1, b1, b2) != ccw(a2, b1, b2) and ccw(a1, a2, b1) != ccw(a1, a2, b2):
                crossings += 1
    return crossings


def check_active_gb_standards(text: str) -> list[str]:
    """Return any deprecated GB standard citations found in text."""
    return [pat for pat in DEPRECATED_GB_PATTERNS if re.search(pat, text)]


def check_stacked_deviation_syntax(text: str) -> bool:
    """Validate native MTEXT stacked limit deviation syntax (ASCII '^' and no full-width Unicode glyphs)."""
    if not text or any(ord(ch) >= 0xFFE0 for ch in text):
        return False
    return bool(re.search(r"\{\\H\d+(?:\.\d+)?x;\\S[^\^;]+\^[^;]+;\}", text))


def check_bolt_bom_naming(gb_code: str, part_name: str) -> bool:
    """GB/T 5783 full-thread hex bolts must be named 螺栓 (never 六角头螺钉)."""
    if re.search(r"GB/T\s*5783", gb_code):
        if "螺钉" in part_name:
            return False
        return "螺栓" in part_name
    return True
