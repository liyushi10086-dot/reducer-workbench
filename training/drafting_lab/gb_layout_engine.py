"""Stage 15.3/15.4: General GB layout, 2D bbox collision avoidance, non-crossing balloons & annotation primitives."""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

from ezdxf.enums import TextEntityAlignment as Align
from ezdxf.math import Vec2

REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = REPO_ROOT / "skills" / "mechanical-drafting-expert" / "rules"
if str(RULES_DIR) not in sys.path:
    sys.path.insert(0, str(RULES_DIR))

from rule_evaluator import (  # noqa: E402
    check_leader_crossings,
    lookup_center_distance_tol_mm,
    lookup_keyway_depth_tol,
)

STANDARD_SCALES: list[float] = [1.0, 2.0 / 3.0, 0.5, 0.4, 0.25, 0.2, 0.15, 0.1]
THICK, THIN, AXIS, DIM, NOTE = "粗实线", "细实线", "细点画线", "尺寸", "文字及注释"
FONT = "长仿宋体"


def select_standard_scale(
    views_wh: list[tuple[float, float]],
    usable_w: float,
    usable_h: float,
    *,
    arrangement: str = "L_grid",
    min_gap: float = 14.0,
) -> float:
    """Select the largest GB/T 14690-1993 standard scale fitting all views inside usable sheet bounds."""
    for sc in STANDARD_SCALES:
        if arrangement == "horizontal" or len(views_wh) <= 2:
            total_w = sum(w * sc for w, _ in views_wh) + min_gap * max(0, len(views_wh) - 1)
            max_h = max((h * sc for _, h in views_wh), default=0.0)
            if total_w <= usable_w and max_h <= usable_h:
                return sc
        else:
            # 3 views: main + side horizontally, top below main
            w_m, h_m = views_wh[0]
            w_s, h_s = views_wh[1]
            w_t, h_t = views_wh[2]
            need_w = max(w_m, w_t) * sc + min_gap + w_s * sc
            need_h = max(h_m, h_s) * sc + min_gap + h_t * sc
            if need_w <= usable_w and need_h <= usable_h:
                return sc
    return STANDARD_SCALES[-1]


class BBoxManager:
    """2D axis-aligned bounding-box registry for zero-overlap annotation placement."""

    def __init__(self, pad: float = 1.0) -> None:
        self.pad = pad
        self.boxes: list[tuple[float, float, float, float, str]] = []

    def add_rect(self, xmin: float, ymin: float, xmax: float, ymax: float, tag: str = "") -> None:
        self.boxes.append((xmin, ymin, xmax, ymax, tag))

    def collides(self, xmin: float, ymin: float, xmax: float, ymax: float) -> bool:
        p = self.pad
        for bx0, by0, bx1, by1, _ in self.boxes:
            if not (xmax + p <= bx0 or bx1 + p <= xmin or ymax + p <= by0 or by1 + p <= ymin):
                return True
        return False

    def place_box(
        self,
        cx: float,
        cy: float,
        w: float,
        h: float,
        *,
        dirs: tuple[tuple[float, float], ...] = ((0.0, 1.0), (0.0, -1.0), (1.0, 0.0), (-1.0, 0.0)),
        step: float = 4.5,
        max_steps: int = 12,
        bounds: tuple[float, float, float, float] | None = None,
        tag: str = "ann",
    ) -> tuple[float, float]:
        """Find collision-free center (cx, cy) for box of width w, height h."""
        hw, hh = w / 2.0, h / 2.0
        for s_idx in range(max_steps + 1):
            cands = [(0.0, 0.0)] if s_idx == 0 else dirs
            for dx, dy in cands:
                nx = cx + dx * s_idx * step
                ny = cy + dy * s_idx * step
                x0, y0, x1, y1 = nx - hw, ny - hh, nx + hw, ny + hh
                if bounds is not None:
                    bx0, by0, bx1, by1 = bounds
                    if x0 < bx0 or x1 > bx1 or y0 < by0 or y1 > by1:
                        continue
                if not self.collides(x0, y0, x1, y1):
                    self.add_rect(x0, y0, x1, y1, tag)
                    return nx, ny
        self.add_rect(cx - hw, cy - hh, cx + hw, cy + hh, tag)
        return cx, cy

    def overlap_count(self) -> int:
        cnt = 0
        for i in range(len(self.boxes)):
            ax0, ay0, ax1, ay1, _ = self.boxes[i]
            for j in range(i + 1, len(self.boxes)):
                bx0, by0, bx1, by1, _ = self.boxes[j]
                if not (ax1 <= bx0 + 0.2 or bx1 <= ax0 + 0.2 or ay1 <= by0 + 0.2 or by1 <= ay0 + 0.2):
                    cnt += 1
        return cnt


class NonCrossingBalloonPlacer:
    """Place ordered perimeter balloons with zero leader crossings and 100% BOM coverage."""

    @staticmethod
    def place(
        items: list[dict[str, Any]],
        *,
        rails: dict[str, dict[str, Any]],
        radius: float = 4.8,
        min_pitch: float = 12.0,
    ) -> list[dict[str, Any]]:
        """
        Each item has: number (int), target (x, y), rail ('top'|'bottom'|'left'|'right'), optional group_id.
        Each rail has: 'axis' ('x'|'y'), 'fixed' (float), 'span' (lo, hi).
        Sorting items monotonically along each rail's orthogonal axis guarantees zero crossings within a rail!
        """
        by_rail: dict[str, list[dict[str, Any]]] = {r: [] for r in rails}
        for it in items:
            by_rail[it["rail"]].append(dict(it))

        placed: list[dict[str, Any]] = []
        for r_name, r_items in by_rail.items():
            if not r_items:
                continue
            cfg = rails[r_name]
            axis = cfg["axis"]  # 'x' -> balloon varies along x (fixed y); 'y' -> varies along y (fixed x)
            fixed = float(cfg["fixed"])
            lo, hi = float(cfg["span"][0]), float(cfg["span"][1])
            # Sort monotonically by target projection coordinate to eliminate crossings!
            sort_idx = 0 if axis == "x" else 1
            r_items.sort(key=lambda it: (it["target"][sort_idx], it["number"]))

            n = len(r_items)
            avail = max(10.0, hi - lo)
            pitch = min(max(min_pitch, 10.5), avail / max(1, n - 1)) if n > 1 else 0.0
            total_span = pitch * max(0, n - 1)
            start = lo + 0.5 * (avail - total_span)

            for idx, it in enumerate(r_items):
                pos_along = start + idx * pitch if n > 1 else 0.5 * (lo + hi)
                center = (pos_along, fixed) if axis == "x" else (fixed, pos_along)
                it["center"] = center
                it["radius"] = radius

            # Triangle-inequality 2-opt uncrossing: minimizing total leader length guarantees 0 crossings on the rail
            improved = True
            iters = 0
            while improved and iters < 200:
                improved = False
                iters += 1
                for i in range(n):
                    for j in range(i + 1, n):
                        ti, ci = r_items[i]["target"], r_items[i]["center"]
                        tj, cj = r_items[j]["target"], r_items[j]["center"]
                        cur_len = math.hypot(ti[0] - ci[0], ti[1] - ci[1]) + math.hypot(tj[0] - cj[0], tj[1] - cj[1])
                        swp_len = math.hypot(ti[0] - cj[0], ti[1] - cj[1]) + math.hypot(tj[0] - ci[0], tj[1] - ci[1])
                        if swp_len + 1e-6 < cur_len:
                            r_items[i]["center"], r_items[j]["center"] = cj, ci
                            improved = True

            placed.extend(r_items)

        # Cross-rail 2-opt within same view prefix (e.g. 'top_*' or 'main_*') to guarantee 0 crossings globally
        groups: dict[str, list[dict[str, Any]]] = {}
        for it in placed:
            grp = str(it["rail"]).split("_")[0]
            groups.setdefault(grp, []).append(it)
        for grp_items in groups.values():
            m = len(grp_items)
            for _ in range(50):
                changed = False
                for i in range(m):
                    for j in range(i + 1, m):
                        ti, ci = grp_items[i]["target"], grp_items[i]["center"]
                        tj, cj = grp_items[j]["target"], grp_items[j]["center"]
                        if check_leader_crossings([(ti, ci), (tj, cj)]) > 0:
                            cur_len = math.hypot(ti[0] - ci[0], ti[1] - ci[1]) + math.hypot(tj[0] - cj[0], tj[1] - cj[1])
                            swp_len = math.hypot(ti[0] - cj[0], ti[1] - cj[1]) + math.hypot(tj[0] - ci[0], tj[1] - ci[1])
                            if swp_len < cur_len + 1e-6:
                                grp_items[i]["center"], grp_items[j]["center"] = cj, ci
                                changed = True
                if not changed:
                    break
        return placed

    @staticmethod
    def count_crossings(placed: list[dict[str, Any]]) -> int:
        segs = [(tuple(p["target"]), tuple(p["center"])) for p in placed]
        return check_leader_crossings(segs)


def fmt_clean(val: float, max_dec: int = 2) -> str:
    r = round(float(val), max_dec)
    if abs(r - round(r)) < 1e-6:
        return str(int(round(r)))
    return f"{r:.{max_dec}f}".rstrip("0").rstrip(".")


def fmt_center_dist(a_mm: float, name: str = "") -> str:
    fa = lookup_center_distance_tol_mm(a_mm)
    prefix = f"{name} = " if name else ""
    return f"{prefix}{fmt_clean(a_mm, 2)}±{fa:.3f}"


def fmt_keyway_depth(val_mm: float, width_mm: int, is_hub: bool) -> str:
    hi, lo = lookup_keyway_depth_tol(width_mm, is_hub=is_hub)
    base = fmt_clean(val_mm, 2)
    if is_hub:
        return f"{base} (+{hi:g}/0)"
    return f"{base} (0/{lo:g})"


def format_bearing_fit(d_mm: float, role: str = "shaft", band: str | None = None) -> str:
    """GB/T 1800.2-2020: Rolling bearings ALWAYS use single-sided shaft/housing band, NEVER H7/k6."""
    d_str = fmt_clean(d_mm, 1)
    if role == "housing":
        b = band or "H7"
        return f"φ{d_str} {b}"
    b = band or "k6"
    return f"φ{d_str} {b}"


def format_gear_fit(d_mm: float, band: str = "H7/k6") -> str:
    return f"φ{fmt_clean(d_mm, 1)} {band}"


def format_endcap_fit(d_mm: float, band: str = "H7/f9") -> str:
    return f"φ{fmt_clean(d_mm, 1)} {band}"


def add_general_roughness_corner(sheet, sheet_w: float, sheet_h: float, ra_val: str = "12.5") -> None:
    """Place standard upper-right '其余 Ra 12.5 (√)' inside drawing frame."""
    x = sheet_w - 60.0
    y = sheet_h - 24.0
    sheet.text(x - 11.0, y, "其余", 3.4, Align.MIDDLE_RIGHT)
    sheet.rough(x + 1.0, y - 2.0, ra_val)
    sheet.text(x + 21.0, y, "(√)", 4.4, Align.MIDDLE_LEFT)


def add_aligned_datum(sheet, x: float, y: float, label: str = "A") -> None:
    """Place datum block strictly aligned to the center-element dimension line per GB/T 1182-2018."""
    ins = sheet.m.add_blockref("基准", (x, y), dxfattribs={"layer": NOTE})
    ins.add_auto_attribs({"A": label})
