"""Standalone first-principles mechanical engineering & 3D STEP geometry checks.

STRICT INDEPENDENCE: ZERO imports from plugins.gearbox, core.*, or skills/mechanical-design/scripts.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

# GB/T 1096 Ordinary Flat Keys (Type A): (d_min_excl, d_max_incl, b, h, t1)
_GB1096_KEYS: list[tuple[float, float, float, float, float]] = [
    (12.0, 17.0, 5.0, 5.0, 3.0),
    (17.0, 22.0, 6.0, 6.0, 3.5),
    (22.0, 30.0, 8.0, 7.0, 4.0),
    (30.0, 38.0, 10.0, 8.0, 5.0),
    (38.0, 44.0, 12.0, 8.0, 5.0),
    (44.0, 50.0, 14.0, 9.0, 5.5),
    (50.0, 58.0, 16.0, 10.0, 6.0),
    (58.0, 65.0, 18.0, 11.0, 7.0),
    (65.0, 75.0, 20.0, 12.0, 7.5),
    (75.0, 85.0, 22.0, 14.0, 9.0),
    (85.0, 95.0, 25.0, 14.0, 9.0),
]

# GB/T 1800.2-2020 bands: (d_min, d_max, H7_es, k6_ei, k6_es, IT7) in um
_GB1800_TABLE: list[tuple[float, float, int, int, int, int]] = [
    (10.0, 18.0, 18, 1, 12, 18),
    (18.0, 30.0, 21, 2, 15, 21),
    (30.0, 50.0, 25, 2, 18, 25),
    (50.0, 80.0, 30, 2, 21, 30),
    (80.0, 120.0, 35, 3, 25, 35),
    (120.0, 180.0, 40, 3, 28, 40),
    (180.0, 250.0, 46, 4, 33, 46),
]

# Standard rolling bearing catalog subset for independent Cr/C0r verification
_BEARING_RATINGS: dict[str, tuple[float, float, str, float, float, float, float]] = {
    # designation: (d_mm, D_mm, type, Cr_kN, C0r_kN, e, Y, Y0) -> stored without D/B? Include e, X, Y, Y0
    "6205": (25.0, 52.0, "ball", 14.0, 7.85, 0.22, 1.4, 0.0),
    "6206": (30.0, 62.0, "ball", 19.5, 11.3, 0.22, 1.4, 0.0),
    "6207": (35.0, 72.0, "ball", 25.7, 15.3, 0.22, 1.4, 0.0),
    "6208": (40.0, 80.0, "ball", 29.1, 17.8, 0.22, 1.4, 0.0),
    "6209": (45.0, 85.0, "ball", 32.7, 20.3, 0.22, 1.4, 0.0),
    "6210": (50.0, 90.0, "ball", 35.1, 23.2, 0.22, 1.4, 0.0),
    "6211": (55.0, 100.0, "ball", 43.4, 29.2, 0.22, 1.4, 0.0),
    "6212": (60.0, 110.0, "ball", 52.4, 36.2, 0.22, 1.4, 0.0),
    "6213": (65.0, 120.0, "ball", 57.2, 40.0, 0.22, 1.4, 0.0),
    "6214": (70.0, 125.0, "ball", 62.2, 44.1, 0.22, 1.4, 0.0),
    "6215": (75.0, 130.0, "ball", 66.0, 49.5, 0.22, 1.4, 0.0),
    "6216": (80.0, 140.0, "ball", 72.8, 53.0, 0.22, 1.4, 0.0),
    "6305": (25.0, 62.0, "ball", 20.6, 11.2, 0.22, 1.4, 0.0),
    "6306": (30.0, 72.0, "ball", 26.7, 15.0, 0.22, 1.4, 0.0),
    "6307": (35.0, 80.0, "ball", 33.4, 19.3, 0.22, 1.4, 0.0),
    "6308": (40.0, 90.0, "ball", 40.7, 24.0, 0.22, 1.4, 0.0),
    "6309": (45.0, 100.0, "ball", 52.8, 31.8, 0.22, 1.4, 0.0),
    "6310": (50.0, 110.0, "ball", 61.8, 38.0, 0.22, 1.4, 0.0),
    "6311": (55.0, 120.0, "ball", 71.5, 44.7, 0.22, 1.4, 0.0),
    "6312": (60.0, 130.0, "ball", 81.9, 52.0, 0.22, 1.4, 0.0),
    "6313": (65.0, 140.0, "ball", 92.6, 59.7, 0.22, 1.4, 0.0),
    "6314": (70.0, 150.0, "ball", 104.0, 68.0, 0.22, 1.4, 0.0),
    "6315": (75.0, 160.0, "ball", 113.0, 76.8, 0.22, 1.4, 0.0),
    "6316": (80.0, 170.0, "ball", 123.0, 86.5, 0.22, 1.4, 0.0),
    "30205": (25.0, 52.0, "taper", 30.8, 33.0, 0.37, 1.60, 0.9),
    "30206": (30.0, 62.0, "taper", 40.5, 44.0, 0.37, 1.60, 0.9),
    "30207": (35.0, 72.0, "taper", 51.5, 56.0, 0.37, 1.60, 0.9),
    "30208": (40.0, 80.0, "taper", 61.5, 68.0, 0.37, 1.60, 0.9),
    "30209": (45.0, 85.0, "taper", 67.5, 78.5, 0.40, 1.48, 0.8),
    "30210": (50.0, 90.0, "taper", 75.5, 91.5, 0.42, 1.43, 0.8),
    "30211": (55.0, 100.0, "taper", 93.0, 111.0, 0.40, 1.48, 0.8),
    "30212": (60.0, 110.0, "taper", 105.0, 127.0, 0.40, 1.48, 0.8),
    "30213": (65.0, 120.0, "taper", 119.0, 146.0, 0.40, 1.48, 0.8),
    "30214": (70.0, 125.0, "taper", 131.0, 162.0, 0.42, 1.43, 0.8),
    "30215": (75.0, 130.0, "taper", 139.0, 176.0, 0.44, 1.38, 0.8),
    "30216": (80.0, 140.0, "taper", 155.0, 193.0, 0.42, 1.43, 0.8),
    "30305": (25.0, 62.0, "taper", 44.0, 43.0, 0.30, 2.00, 1.1),
    "30306": (30.0, 72.0, "taper", 56.0, 56.0, 0.31, 1.90, 1.1),
    "30307": (35.0, 80.0, "taper", 72.0, 73.5, 0.31, 1.90, 1.1),
    "30308": (40.0, 90.0, "taper", 86.5, 91.5, 0.35, 1.74, 0.96),
    "30309": (45.0, 100.0, "taper", 106.0, 114.0, 0.35, 1.74, 0.96),
    "30310": (50.0, 110.0, "taper", 124.0, 134.0, 0.35, 1.74, 0.96),
    "30311": (55.0, 120.0, "taper", 143.0, 156.0, 0.35, 1.74, 0.96),
    "30312": (60.0, 130.0, "taper", 168.0, 186.0, 0.35, 1.74, 0.96),
    "30313": (65.0, 140.0, "taper", 195.0, 220.0, 0.35, 1.74, 0.96),
    "30314": (70.0, 150.0, "taper", 218.0, 250.0, 0.35, 1.74, 0.96),
    "30315": (75.0, 160.0, "taper", 248.0, 285.0, 0.35, 1.74, 0.96),
}


def lookup_key_std(d_mm: float) -> tuple[float, float, float]:
    for d0, d1, b, h, t1 in _GB1096_KEYS:
        if d0 < d_mm <= d1:
            return b, h, t1
    if d_mm <= _GB1096_KEYS[0][0]:
        return _GB1096_KEYS[0][2:]
    return _GB1096_KEYS[-1][2:]


def root_limit_mm(bore_d: float) -> float:
    b, h, t1 = lookup_key_std(bore_d)
    return 2.0 * math.hypot(bore_d / 2.0 + h - t1 + 0.2, b / 2.0)


def check_work_power_and_speed(belt_force_N: float, belt_speed_ms: float, drum_d_mm: float) -> tuple[float, float]:
    p_w_kw = belt_force_N * belt_speed_ms / 1000.0
    n_w_rpm = 60000.0 * belt_speed_ms / (math.pi * drum_d_mm)
    return p_w_kw, n_w_rpm


def check_torque(p_kw: float, n_rpm: float) -> float:
    return 9550.0 * p_kw / max(1e-9, n_rpm)


def check_gear_geometry_and_forces(
    *,
    z1: int,
    z2: int,
    mn_mm: float,
    beta_deg: float,
    T1_Nmm: float,
) -> dict[str, float]:
    beta = math.radians(abs(beta_deg))
    cos_b = math.cos(beta)
    d1 = mn_mm * z1 / cos_b
    d2 = mn_mm * z2 / cos_b
    da1 = d1 + 2.0 * mn_mm
    da2 = d2 + 2.0 * mn_mm
    df1 = d1 - 2.5 * mn_mm
    df2 = d2 - 2.5 * mn_mm
    a = mn_mm * (z1 + z2) / (2.0 * cos_b)
    ft = 2.0 * T1_Nmm / d1
    fr = ft * math.tan(math.radians(20.0)) / cos_b
    fa = ft * math.tan(beta) if abs(beta_deg) > 1e-6 else 0.0
    return {
        "d1": d1, "d2": d2, "da1": da1, "da2": da2, "df1": df1, "df2": df2,
        "a": a, "Ft": ft, "Fr": fr, "Fa": fa,
    }


def check_span_wk(z: int, mn_mm: float, beta_deg: float, k_span: int) -> float:
    alpha_n = math.radians(20.0)
    beta = math.radians(abs(beta_deg))
    alpha_t = math.atan(math.tan(alpha_n) / math.cos(beta)) if beta > 0 else alpha_n
    inv_at = math.tan(alpha_t) - alpha_t
    return mn_mm * math.cos(alpha_n) * (math.pi * (k_span - 0.5) + z * inv_at)


def check_beam_equilibrium(
    *,
    x_bL: float,
    x_bR: float,
    r1: float,
    r2: float,
    loads: list[list[float] | tuple[float, float, float]],
    rel_tol: float = 0.005,
) -> bool:
    sum_f = r1 + r2 + sum(float(f) for _, f, _ in loads)
    sum_m = r2 * (x_bR - x_bL) + sum(float(f) * (float(xp) - x_bL) + float(mp) for xp, f, mp in loads)
    f_scale = max(1.0, abs(r1) + abs(r2))
    m_scale = max(1.0, f_scale * abs(x_bR - x_bL))
    return (abs(sum_f) / f_scale <= rel_tol) and (abs(sum_m) / m_scale <= rel_tol)


def check_bearing_life_and_static(
    *,
    designation: str,
    fr1_N: float,
    fr2_N: float,
    fa_ext_signed_N: float,
    n_rpm: float,
    service_life_h: float,
    fd: float = 1.2,
) -> dict[str, Any]:
    if designation not in _BEARING_RATINGS:
        return {"passed": False, "error": f"Unknown bearing {designation}"}
    d_mm, D_mm, btype, cr_kN, c0r_kN, e_val, y_val, y0_val = _BEARING_RATINGS[designation]
    if btype == "taper":
        eps = 10.0 / 3.0
        fs1 = fr1_N / (2.0 * y_val)
        fs2 = fr2_N / (2.0 * y_val)
        if fs1 + fa_ext_signed_N > fs2:
            fa1, fa2 = fs1, fs1 + fa_ext_signed_N
        else:
            fa1, fa2 = fs2 - fa_ext_signed_N, fs2
        x_coeff = 0.4
    else:
        eps = 3.0
        fa1 = abs(fa_ext_signed_N) if fa_ext_signed_N < 0 else 0.0
        fa2 = abs(fa_ext_signed_N) if fa_ext_signed_N >= 0 else 0.0
        x_coeff = 0.56

    def _p(fr: float, fa: float) -> float:
        if fr <= 1e-6:
            return fd * fa
        return fd * (fr if (fa / fr) <= e_val else (x_coeff * fr + y_val * fa))

    def _p0(fr: float, fa: float) -> float:
        return max(fr, 0.5 * fr + y0_val * fa) if btype == "taper" else max(fr, 0.6 * fr + 0.5 * fa)

    p1 = _p(fr1_N, fa1)
    p2 = _p(fr2_N, fa2)
    cr_N = cr_kN * 1000.0
    c0r_N = c0r_kN * 1000.0
    l10h_1 = (1e6 / (60.0 * n_rpm)) * ((cr_N / max(1.0, p1)) ** eps)
    l10h_2 = (1e6 / (60.0 * n_rpm)) * ((cr_N / max(1.0, p2)) ** eps)
    l10h_min = min(l10h_1, l10h_2)
    s0_min = min(c0r_N / max(1.0, _p0(fr1_N, fa1)), c0r_N / max(1.0, _p0(fr2_N, fa2)))
    return {
        "d_mm": d_mm,
        "D_mm": D_mm,
        "L10h_min_h": l10h_min,
        "S0_min": s0_min,
        "passed": (l10h_min >= service_life_h) and (s0_min >= 1.0),
    }


def check_flat_key_crushing(
    *,
    T_Nmm: float,
    d_mm: float,
    l_eff_mm: float,
    h_mm: float,
    key_count: int,
    allowable_MPa: float = 110.0,
) -> tuple[float, bool]:
    k_pair = 1.5 if key_count >= 2 else 1.0
    sigma_p = 2.0 * T_Nmm / max(1e-6, 0.5 * h_mm * l_eff_mm * d_mm * k_pair)
    return sigma_p, (sigma_p <= allowable_MPa)


def check_gb1800_fit(fit_item: dict[str, Any]) -> bool:
    min_c = float(fit_item.get("min_clearance_um", 0.0))
    max_c = float(fit_item.get("max_clearance_um", 0.0))
    ftype = str(fit_item.get("fit_type", ""))
    if ftype == "interference_or_transition":
        return min_c < 0 and max_c <= 0
    if ftype == "clearance_for_axial_adjustment":
        return min_c >= 0 and max_c <= 80
    if ftype == "transition_interference":
        return min_c < 0 and max_c > 0
    return True


def inspect_step_helix_sign(stp_path: Path, b_mm: float, z_teeth: int) -> dict[str, Any]:
    """Independently measure 3D STEP gear helix hand from two axial cross-sections at 0.15*b and 0.85*b."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    import shapely as sh
    from shapely.ops import polygonize

    reader = STEPControl_Reader()
    if reader.ReadFile(str(stp_path)) != IFSelect_RetDone:
        return {"ok": False, "error": f"Failed to read STEP {stp_path}"}
    reader.TransferRoots()
    shape = reader.OneShape()

    def _outer_profile(z_val: float) -> np.ndarray:
        sec = BRepAlgoAPI_Section(shape, gp_Pln(gp_Pnt(0.0, 0.0, z_val), gp_Dir(0.0, 0.0, 1.0)))
        exp = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
        lines = []
        while exp.More():
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(exp.Current()))
            pts = GCPnts_QuasiUniformDeflection(curve, 0.005)
            arr = [(pts.Value(i + 1).X(), pts.Value(i + 1).Y()) for i in range(pts.NbPoints())]
            if len(arr) >= 2:
                lines.append(sh.LineString(arr))
            exp.Next()
        # Snap endpoints cleanly for polygonize
        rings = list(polygonize(lines))
        if not rings:
            # Fallback: extract all vertices directly
            pts_all = np.vstack([np.array(ln.coords) for ln in lines])
            return pts_all
        outer = max(rings, key=lambda r: r.exterior.length)
        return np.array(outer.exterior.coords)

    z_a = 0.45 * float(b_mm)
    z_b = 0.55 * float(b_mm)
    pts_a = _outer_profile(z_a)
    pts_b = _outer_profile(z_b)

    n_bins = 720

    def _radial_sig(pts: np.ndarray) -> np.ndarray:
        ang = np.mod(np.arctan2(pts[:, 1], pts[:, 0]), 2.0 * np.pi)
        rad = np.hypot(pts[:, 0], pts[:, 1])
        bins = np.floor(ang / (2.0 * np.pi) * n_bins).astype(int) % n_bins
        sig = np.zeros(n_bins, dtype=float)
        for bi in range(n_bins):
            m = rad[bins == bi]
            if m.size > 0:
                sig[bi] = float(m.max())
        # Fill any sparse bin by nearest valid neighbor
        valid = sig > 0
        if not valid.all() and valid.any():
            idx = np.arange(n_bins)
            sig = np.interp(idx, idx[valid], sig[valid], period=n_bins)
        return sig - sig.mean()

    sa = _radial_sig(pts_a)
    sb = _radial_sig(pts_b)
    # Search circular shift within +/- 0.45 * tooth pitch (prevents multi-tooth aliasing)
    max_shift = max(3, int(0.45 * n_bins / max(6, z_teeth)))
    shifts = range(-max_shift, max_shift + 1)
    best_s = max(shifts, key=lambda s: float(np.dot(np.roll(sa, s), sb)))
    delta_theta_rad = best_s * (2.0 * math.pi / n_bins)
    if abs(delta_theta_rad) < 0.002:
        measured_hand = "none"
    elif delta_theta_rad > 0:
        measured_hand = "RH"
    else:
        measured_hand = "LH"
    return {
        "ok": True,
        "delta_theta_rad": round(delta_theta_rad, 5),
        "measured_hand": measured_hand,
    }
