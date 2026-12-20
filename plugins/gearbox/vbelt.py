"""Front-end V-belt drive design module (濮良贵《机械设计》第10版 第8章 / GB/T 11544)."""
from __future__ import annotations

import math
from typing import Any

ETA_VBELT = 0.96

# GB/T 11544 / 濮良贵 表8-2, 表8-3, 表8-7
VBELT_SECTIONS: dict[str, dict[str, Any]] = {
    "Z": {
        "d_min_mm": 50.0,
        "q_kg_m": 0.06,
        "L0_base_mm": 1000.0,
        "p0_table": {
            50.0: [(720, 0.25), (960, 0.31), (1440, 0.42), (2880, 0.65)],
            63.0: [(720, 0.38), (960, 0.48), (1440, 0.66), (2880, 1.05)],
            71.0: [(720, 0.46), (960, 0.59), (1440, 0.81), (2880, 1.28)],
            80.0: [(720, 0.56), (960, 0.72), (1440, 0.99), (2880, 1.56)],
            90.0: [(720, 0.67), (960, 0.86), (1440, 1.18), (2880, 1.85)],
            100.0: [(720, 0.78), (960, 1.00), (1440, 1.38), (2880, 2.12)],
        },
        "dp0_1440": 0.11,
    },
    "A": {
        "d_min_mm": 75.0,
        "q_kg_m": 0.10,
        "L0_base_mm": 1700.0,
        "p0_table": {
            75.0: [(720, 0.58), (960, 0.72), (1440, 0.95), (2880, 1.32)],
            90.0: [(720, 0.85), (960, 1.07), (1440, 1.44), (2880, 2.08)],
            100.0: [(720, 1.03), (960, 1.31), (1440, 1.78), (2880, 2.58)],
            112.0: [(720, 1.25), (960, 1.59), (1440, 2.17), (2880, 3.12)],
            125.0: [(720, 1.49), (960, 1.90), (1440, 2.59), (2880, 3.66)],
            140.0: [(720, 1.76), (960, 2.25), (1440, 3.06), (2880, 4.20)],
        },
        "dp0_1440": 0.17,
    },
    "B": {
        "d_min_mm": 125.0,
        "q_kg_m": 0.17,
        "L0_base_mm": 2240.0,
        "p0_table": {
            125.0: [(720, 1.78), (960, 2.24), (1440, 3.02), (2880, 4.10)],
            140.0: [(720, 2.22), (960, 2.81), (1440, 3.79), (2880, 5.12)],
            160.0: [(720, 2.81), (960, 3.55), (1440, 4.78), (2880, 6.20)],
            180.0: [(720, 3.38), (960, 4.27), (1440, 5.72), (2880, 7.05)],
            200.0: [(720, 3.94), (960, 4.97), (1440, 6.60), (2880, 7.65)],
        },
        "dp0_1440": 0.30,
    },
    "C": {
        "d_min_mm": 200.0,
        "q_kg_m": 0.30,
        "L0_base_mm": 3150.0,
        "p0_table": {
            200.0: [(720, 4.70), (960, 5.88), (1440, 7.65), (2880, 8.20)],
            224.0: [(720, 5.76), (960, 7.20), (1440, 9.28), (2880, 9.50)],
            250.0: [(720, 6.88), (960, 8.58), (1440, 10.9), (2880, 10.6)],
            280.0: [(720, 8.12), (960, 10.1), (1440, 12.5), (2880, 11.4)],
            315.0: [(720, 9.50), (960, 11.7), (1440, 14.1), (2880, 12.0)],
        },
        "dp0_1440": 0.61,
    },
}

STD_DD_MM = [
    50.0, 56.0, 63.0, 71.0, 75.0, 80.0, 90.0, 100.0, 112.0, 125.0, 140.0, 160.0,
    180.0, 200.0, 224.0, 250.0, 280.0, 315.0, 355.0, 400.0, 450.0, 500.0, 560.0, 630.0, 710.0, 800.0,
]

STD_LD_MM = [
    630.0, 710.0, 800.0, 900.0, 1000.0, 1120.0, 1250.0, 1400.0, 1600.0, 1800.0,
    2000.0, 2240.0, 2500.0, 2800.0, 3150.0, 3550.0, 4000.0,
]

# Wrap angle factor K_alpha (濮良贵 表8-5)
_K_ALPHA_PTS = [
    (90.0, 0.68), (100.0, 0.74), (110.0, 0.79), (120.0, 0.82), (130.0, 0.86),
    (140.0, 0.89), (150.0, 0.92), (160.0, 0.95), (170.0, 0.98), (180.0, 1.00),
]


def _interp_1d(x: float, pts: list[tuple[float, float]]) -> float:
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        if x0 <= x <= x1:
            t = (x - x0) / max(1e-9, x1 - x0)
            return y0 + t * (y1 - y0)
    return pts[-1][1]


def _interp_p0(section: str, d_d1: float, n1_rpm: float) -> float:
    tbl = VBELT_SECTIONS[section]["p0_table"]
    ds = sorted(tbl.keys())
    d_clamped = max(ds[0], min(ds[-1], d_d1))
    lo_d = max(d for d in ds if d <= d_clamped)
    hi_d = min(d for d in ds if d >= d_clamped)
    p_lo = _interp_1d(n1_rpm, tbl[lo_d])
    p_hi = _interp_1d(n1_rpm, tbl[hi_d])
    if hi_d == lo_d:
        return p_lo
    return p_lo + (d_clamped - lo_d) / (hi_d - lo_d) * (p_hi - p_lo)


def _select_section(p_ca: float, n1_rpm: float) -> str:
    """Choose V-belt section (Z/A/B/C) per 濮良贵 图8-11."""
    if p_ca <= 1.2 and n1_rpm >= 1000.0:
        return "Z"
    if p_ca <= 5.5 or (p_ca <= 7.5 and n1_rpm >= 1400.0):
        return "A"
    if p_ca <= 18.0:
        return "B"
    return "C"


def _snap_pulley_d(d_raw: float) -> float:
    return min(STD_DD_MM, key=lambda d: abs(d - d_raw))


def design_vbelt_drive(
    *,
    p_kw: float,
    n1_rpm: float,
    i_target: float,
    ka: float = 1.1,
) -> dict[str, Any]:
    """Design a standard V-belt drive and return full parameters including radial pressing force Fp."""
    p_ca = ka * p_kw
    order = ["Z", "A", "B", "C"]
    sec = _select_section(p_ca, n1_rpm)
    sec_idx = order.index(sec)

    best: dict[str, Any] | None = None
    for idx in range(sec_idx, len(order)):
        cur_sec = order[idx]
        spec = VBELT_SECTIONS[cur_sec]
        d_min = spec["d_min_mm"]
        # Pick smallest standard d_d1 >= d_min giving v in [5, 25] m/s (prefer >= 6 m/s)
        cand_d1 = [d for d in STD_DD_MM if d >= d_min and 5.0 <= math.pi * d * n1_rpm / 60000.0 <= 25.0]
        if not cand_d1:
            cand_d1 = [d for d in STD_DD_MM if d >= d_min]
        d_d1 = next((d for d in cand_d1 if math.pi * d * n1_rpm / 60000.0 >= 6.5), cand_d1[0])
        v_ms = math.pi * d_d1 * n1_rpm / 60000.0

        d_d2 = _snap_pulley_d(i_target * d_d1)
        if d_d2 <= d_d1:
            d_d2 = next(d for d in STD_DD_MM if d > d_d1)
        i_actual = d_d2 / d_d1

        a0 = 1.2 * (d_d1 + d_d2)
        l0 = 2.0 * a0 + 0.5 * math.pi * (d_d1 + d_d2) + ((d_d2 - d_d1) ** 2) / (4.0 * a0)
        ld_cands = [L for L in STD_LD_MM if L >= 0.9 * l0] or [STD_LD_MM[-1]]

        chosen_ld = ld_cands[0]
        chosen_a = a0
        chosen_alpha = 180.0 - 57.3 * (d_d2 - d_d1) / chosen_a
        for ld in ld_cands:
            a_cand = a0 + (ld - l0) / 2.0
            if a_cand < 0.7 * (d_d1 + d_d2):
                continue
            alpha_cand = 180.0 - 57.3 * (d_d2 - d_d1) / a_cand
            chosen_ld = ld
            chosen_a = a_cand
            chosen_alpha = alpha_cand
            if alpha_cand >= 120.0:
                break

        k_alpha = _interp_1d(chosen_alpha, _K_ALPHA_PTS)
        k_l = max(0.82, min(1.18, (chosen_ld / spec["L0_base_mm"]) ** 0.14))
        p0 = _interp_p0(cur_sec, d_d1, n1_rpm)
        dp0 = spec["dp0_1440"] * (n1_rpm / 1440.0) * (1.0 - 0.5 / max(1.05, i_actual))
        p_per_belt = max(0.05, (p0 + dp0) * k_alpha * k_l)
        z = max(2, int(math.ceil(p_ca / p_per_belt)))

        f0 = 500.0 * ((2.5 - k_alpha) * p_ca) / (k_alpha * z * max(1e-3, v_ms)) + spec["q_kg_m"] * (v_ms ** 2)
        fp = 2.0 * z * f0 * math.sin(math.radians(chosen_alpha / 2.0))

        passed = (5.0 <= v_ms <= 25.0) and (chosen_alpha >= 120.0) and (2 <= z <= 8)
        best = {
            "belt_type": cur_sec,
            "P_kW": round(p_kw, 4),
            "K_A": ka,
            "P_ca_kW": round(p_ca, 4),
            "n1_rpm": round(n1_rpm, 2),
            "d_d1_mm": d_d1,
            "d_d2_mm": d_d2,
            "i_target": round(i_target, 4),
            "i_actual": round(i_actual, 4),
            "v_ms": round(v_ms, 3),
            "L_d_mm": chosen_ld,
            "a_mm": round(chosen_a, 2),
            "alpha1_deg": round(chosen_alpha, 2),
            "K_alpha": round(k_alpha, 3),
            "K_L": round(k_l, 3),
            "P0_kW": round(p0, 3),
            "delta_P0_kW": round(dp0, 3),
            "z": z,
            "F0_N": round(f0, 2),
            "Fp_N": round(fp, 2),
            "passed": passed,
        }
        if z <= 8 and passed:
            break

    assert best is not None
    return best
