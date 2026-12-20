"""Selectable gear design standards for the two-stage cylindrical gear reducer."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


STANDARD_GB = "GB/T 3480-1997 / 濮良贵《机械设计》第10版 & 吴宗泽《机械设计课程设计手册》"
STANDARD_ISO = "ISO 6336"


@dataclass(frozen=True)
class GearStandardConfig:
    standard_id: str
    display_name: str
    elastic_coeff_ZE: float  # MPa^(1/2) for steel-on-steel
    pressure_angle_deg: float
    addendum_coeff_ha: float
    clearance_coeff_c: float
    application_factor_KA: float
    min_contact_safety_SH: float
    min_bending_safety_SF: float
    bearing_life_exp_ball: float
    bearing_life_exp_roller: float
    load_temp_factor_fd: float
    key_allowable_crushing_MPa: float
    shaft_allowable_torsion_tau: float
    shaft_C_coeff_45: float


_STANDARDS: dict[str, GearStandardConfig] = {
    STANDARD_GB: GearStandardConfig(
        standard_id=STANDARD_GB,
        display_name=STANDARD_GB,
        elastic_coeff_ZE=189.8,
        pressure_angle_deg=20.0,
        addendum_coeff_ha=1.0,
        clearance_coeff_c=0.25,
        application_factor_KA=1.25,
        min_contact_safety_SH=1.00,
        min_bending_safety_SF=1.25,
        bearing_life_exp_ball=3.0,
        bearing_life_exp_roller=10.0 / 3.0,
        load_temp_factor_fd=1.2,
        key_allowable_crushing_MPa=110.0,
        shaft_allowable_torsion_tau=35.0,
        shaft_C_coeff_45=112.0,
    ),
    STANDARD_ISO: GearStandardConfig(
        standard_id=STANDARD_ISO,
        display_name="ISO 6336:2019 (Method B)",
        elastic_coeff_ZE=189.8,
        pressure_angle_deg=20.0,
        addendum_coeff_ha=1.0,
        clearance_coeff_c=0.25,
        application_factor_KA=1.25,
        min_contact_safety_SH=1.10,
        min_bending_safety_SF=1.40,
        bearing_life_exp_ball=3.0,
        bearing_life_exp_roller=10.0 / 3.0,
        load_temp_factor_fd=1.2,
        key_allowable_crushing_MPa=105.0,
        shaft_allowable_torsion_tau=32.0,
        shaft_C_coeff_45=115.0,
    ),
}


def resolve_standard(name: str | None) -> GearStandardConfig:
    """Resolve standard name or alias to a GearStandardConfig."""
    if not name:
        return _STANDARDS[STANDARD_GB]
    norm = name.strip().lower()
    if "iso" in norm or "6336" in norm:
        return _STANDARDS[STANDARD_ISO]
    return _STANDARDS[STANDARD_GB]


# Tooth form factor Y_Fa and stress correction factor Y_Sa (GB/T 3480 / 濮良贵 表10-5, x=0)
_ZV_TABLE = [17, 18, 19, 20, 21, 22, 24, 26, 28, 30, 35, 40, 50, 60, 80, 100, 150]
_YFA_TABLE = [2.97, 2.91, 2.85, 2.80, 2.76, 2.72, 2.65, 2.60, 2.55, 2.52, 2.45, 2.40, 2.32, 2.28, 2.22, 2.18, 2.14]
_YSA_TABLE = [1.52, 1.53, 1.54, 1.55, 1.56, 1.57, 1.59, 1.61, 1.62, 1.63, 1.66, 1.68, 1.71, 1.73, 1.77, 1.79, 1.83]


def interp_table(x: float, xs: list[float], ys: list[float]) -> float:
    """Piecewise linear interpolation with clamping."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for idx in range(len(xs) - 1):
        if xs[idx] <= x <= xs[idx + 1]:
            t = (x - xs[idx]) / (xs[idx + 1] - xs[idx])
            return ys[idx] + t * (ys[idx + 1] - ys[idx])
    return ys[-1]


def get_Y_Fa_Y_Sa(z_v: float) -> tuple[float, float]:
    """Return (Y_Fa, Y_Sa) for equivalent tooth count z_v (zero profile shift)."""
    zv_f = [float(v) for v in _ZV_TABLE]
    return interp_table(z_v, zv_f, _YFA_TABLE), interp_table(z_v, zv_f, _YSA_TABLE)


def compute_transverse_contact_ratio(z1: int, z2: int, alpha_t_rad: float) -> float:
    """Compute transverse contact ratio epsilon_alpha for standard external gears."""
    # Exact formula: eps_a = (sqrt(ra1^2 - rb1^2) + sqrt(ra2^2 - rb2^2) - a*sin(alpha_t)) / (pi * mt * cos(alpha_t))
    # Simplified in terms of z1, z2, alpha_t (with ha*cos(beta) approximation or standard):
    cos_a = math.cos(alpha_t_rad)
    sin_a = math.sin(alpha_t_rad)
    # Using standard r = z/2, ra = z/2 + 1, rb = (z/2)*cos(alpha_t)
    t1 = math.sqrt(max(0.0, (z1 / 2.0 + 1.0) ** 2 - (z1 / 2.0 * cos_a) ** 2))
    t2 = math.sqrt(max(0.0, (z2 / 2.0 + 1.0) ** 2 - (z2 / 2.0 * cos_a) ** 2))
    a_norm = (z1 + z2) / 2.0
    return (t1 + t2 - a_norm * sin_a) / (math.pi * cos_a)


def compute_gear_factors(
    *,
    z1: int,
    z2: int,
    beta_deg: float,
    b_mm: float,
    mn_mm: float,
    v_ms: float,
    std: GearStandardConfig,
) -> dict[str, Any]:
    """Compute GB/T 3480 / ISO 6336 contact & bending geometry and load factors."""
    alpha_n = math.radians(std.pressure_angle_deg)
    beta = math.radians(beta_deg)
    cos_b = math.cos(beta)
    tan_b = math.tan(beta)

    alpha_t = math.atan(math.tan(alpha_n) / cos_b) if beta_deg > 0 else alpha_n
    beta_b = math.atan(tan_b * math.cos(alpha_t)) if beta_deg > 0 else 0.0

    # Zone factor Z_H = sqrt(2 * cos(beta_b) / (cos(alpha_t)^2 * tan(alpha_t)))
    z_h = math.sqrt(2.0 * math.cos(beta_b) / (math.cos(alpha_t) ** 2 * math.tan(alpha_t)))

    eps_alpha = compute_transverse_contact_ratio(z1, z2, alpha_t)
    eps_beta = (b_mm * math.sin(beta)) / (math.pi * mn_mm) if beta_deg > 0 else 0.0

    if beta_deg > 0:
        z_eps = math.sqrt(max(0.5, (4.0 - eps_alpha) / 3.0 * (1.0 - min(eps_beta, 1.0)) + min(eps_beta, 1.0) / eps_alpha))
        z_beta = math.sqrt(cos_b)
        y_eps = 0.25 + 0.75 / (eps_alpha / (cos_b ** 2))
        y_beta = max(0.75, 1.0 - min(eps_beta, 1.0) * beta_deg / 120.0)
    else:
        z_eps = math.sqrt((4.0 - eps_alpha) / 3.0)
        z_beta = 1.0
        y_eps = 0.25 + 0.75 / eps_alpha
        y_beta = 1.0

    # Dynamic load factor K_V (Grade 7-8 accuracy, v in m/s)
    k_v = min(1.35, 1.04 + 0.028 * v_ms)
    # Face load distribution factors K_Hbeta, K_Fbeta (symmetric/asymmetric bearing arrangement)
    k_h_beta = 1.12 if beta_deg > 0 else 1.15
    k_f_beta = 1.08 if beta_deg > 0 else 1.10
    # Transverse load distribution factors K_Halpha, K_Falpha
    k_h_alpha = 1.10 if beta_deg > 0 else 1.00
    k_f_alpha = 1.10 if beta_deg > 0 else 1.00

    zv1 = z1 / (cos_b ** 3)
    zv2 = z2 / (cos_b ** 3)
    y_fa1, y_sa1 = get_Y_Fa_Y_Sa(zv1)
    y_fa2, y_sa2 = get_Y_Fa_Y_Sa(zv2)

    return {
        "alpha_t_deg": math.degrees(alpha_t),
        "beta_b_deg": math.degrees(beta_b),
        "Z_H": z_h,
        "Z_E": std.elastic_coeff_ZE,
        "Z_eps": z_eps,
        "Z_beta": z_beta,
        "eps_alpha": eps_alpha,
        "eps_beta": eps_beta,
        "Y_eps": y_eps,
        "Y_beta": y_beta,
        "K_A": std.application_factor_KA,
        "K_V": k_v,
        "K_Hbeta": k_h_beta,
        "K_Fbeta": k_f_beta,
        "K_Halpha": k_h_alpha,
        "K_Falpha": k_f_alpha,
        "K_H": std.application_factor_KA * k_v * k_h_beta * k_h_alpha,
        "K_F": std.application_factor_KA * k_v * k_f_beta * k_f_alpha,
        "zv1": zv1,
        "zv2": zv2,
        "Y_Fa1": y_fa1,
        "Y_Sa1": y_sa1,
        "Y_Fa2": y_fa2,
        "Y_Sa2": y_sa2,
    }


def compute_gear_inspection_params(
    *,
    z: int,
    mn_mm: float,
    beta_deg: float,
    d_mm: float,
    b_mm: float,
    v_ms: float,
    alpha_n_deg: float = 20.0,
    backlash_mm: float = 0.1,
) -> dict[str, Any]:
    """Compute GB/T 10095.1-2008 accuracy grade, span measurement W_k, chordal s_c/h_c, and gear tolerances."""
    grade = 6 if float(v_ms) > 12.0 else 7
    alpha_n = math.radians(alpha_n_deg)
    beta = math.radians(abs(float(beta_deg)))
    cos_b = math.cos(beta)
    alpha_t = math.atan(math.tan(alpha_n) / cos_b) if beta > 0.0 else alpha_n
    inv_alpha_t = math.tan(alpha_t) - alpha_t
    beta_b = math.atan(math.tan(beta) * math.cos(alpha_t)) if beta > 0.0 else 0.0

    z_v = float(z) / (cos_b ** 3)
    k_span = max(2, int(round(z_v / 9.0 + 0.5)))
    w_k_mm = float(mn_mm) * math.cos(alpha_n) * (math.pi * (k_span - 0.5) + float(z) * inv_alpha_t)
    b_min_span_mm = w_k_mm * math.sin(beta_b) + 3.0 if beta > 0.0 else 0.0
    span_valid = float(b_mm) >= b_min_span_mm

    # Fixed chordal tooth thickness & addendum height (x=0, ha*=1.0)
    s_c_mm = float(mn_mm) * (math.pi / 2.0) * (math.cos(alpha_n) ** 2)
    h_c_mm = float(mn_mm) * (1.0 - (math.pi / 8.0) * math.sin(2.0 * alpha_n))

    # GB/T 10095.1-2008 / ISO 1328-1 analytical tolerances (um) for Grade Q
    step = (2.0 ** 0.5) ** (grade - 5)
    f_pt_um = round((0.3 * (float(mn_mm) + 0.4 * math.sqrt(float(d_mm))) + 4.0) * step, 1)
    f_p_um = round((0.3 * float(mn_mm) + 1.25 * math.sqrt(float(d_mm)) + 7.0) * step, 1)
    f_alpha_um = round((3.2 * math.sqrt(float(mn_mm)) + 0.22 * math.sqrt(float(d_mm)) + 0.7) * step, 1)
    f_beta_um = round((0.1 * math.sqrt(float(d_mm)) + 0.63 * math.sqrt(float(b_mm)) + 4.2) * step, 1)

    e_wms_mm = -round(max(0.03, float(backlash_mm) * 0.45), 3)
    e_wmi_mm = -round(max(0.08, float(backlash_mm) * 0.95 + f_pt_um / 1000.0), 3)

    return {
        "accuracy_grade": grade,
        "accuracy_standard": "GB/T 10095.1-2008",
        "accuracy_label": f"{grade}级 GB/T 10095.1-2008",
        "k_span": k_span,
        "W_k_mm": round(w_k_mm, 3),
        "b_min_span_mm": round(b_min_span_mm, 2),
        "span_measurement_valid": span_valid,
        "s_c_mm": round(s_c_mm, 3),
        "h_c_mm": round(h_c_mm, 3),
        "f_pt_um": f_pt_um,
        "F_p_um": f_p_um,
        "F_alpha_um": f_alpha_um,
        "F_beta_um": f_beta_um,
        "E_Wms_mm": e_wms_mm,
        "E_Wmi_mm": e_wmi_mm,
        "source": "GB/T 10095.1-2008 & 吴宗泽《机械设计课程设计手册》第5版",
    }


_SIZE_D_MM = [15.0, 20.0, 30.0, 40.0, 50.0, 60.0, 75.0, 100.0]
_EPS_SIGMA = [0.95, 0.92, 0.88, 0.85, 0.81, 0.79, 0.76, 0.72]
_EPS_TAU = [0.91, 0.89, 0.85, 0.82, 0.79, 0.77, 0.74, 0.70]

_SIGMA_B_AXIS = [500.0, 600.0, 700.0, 800.0, 1000.0, 1200.0]
_BETA_FINISH = [0.94, 0.92, 0.90, 0.88, 0.85, 0.83]

_KEYWAY_KSIGMA = [1.60, 1.76, 1.92, 2.04, 2.25, 2.40]
_KEYWAY_KTAU = [1.38, 1.54, 1.68, 1.78, 1.95, 2.08]

_PRESS_KSIGMA_OVER_EPS = [2.05, 2.25, 2.45, 2.65, 3.00, 3.30]
_PRESS_KTAU_OVER_EPS = [1.55, 1.70, 1.85, 2.00, 2.25, 2.45]


def lookup_fatigue_factors(
    *,
    section_type: str,
    d_mm: float,
    sigma_b_MPa: float,
    D_mm: float | None = None,
    fillet_r_mm: float | None = None,
    fit_class: str = "k6",
) -> dict[str, Any]:
    """Return shaft fatigue stress concentration, size, and surface factors (濮良贵 第10版 附表3-1~3-6)."""
    eps_sigma = interp_table(float(d_mm), _SIZE_D_MM, _EPS_SIGMA)
    eps_tau = interp_table(float(d_mm), _SIZE_D_MM, _EPS_TAU)
    beta = interp_table(float(sigma_b_MPa), _SIGMA_B_AXIS, _BETA_FINISH)

    if section_type == "keyway":
        k_sig = interp_table(float(sigma_b_MPa), _SIGMA_B_AXIS, _KEYWAY_KSIGMA)
        k_tau = interp_table(float(sigma_b_MPa), _SIGMA_B_AXIS, _KEYWAY_KTAU)
        k_sig_eps = k_sig / eps_sigma
        k_tau_eps = k_tau / eps_tau
        src = "濮良贵《机械设计》第10版 附表3-1~3-4 (平键槽应力集中)"
    elif section_type == "shoulder_fillet":
        r_val = float(fillet_r_mm) if fillet_r_mm is not None else 1.5
        d_outer = float(D_mm) if D_mm is not None else float(d_mm) + 6.0
        r_over_d = max(0.015, min(0.10, r_val / max(1.0, float(d_mm))))
        d_ratio = max(1.05, min(1.50, d_outer / max(1.0, float(d_mm))))
        # Interpolate shoulder fillet concentration wrt r/d, D/d, and sigma_b
        base_sig = interp_table(r_over_d, [0.015, 0.03, 0.05, 0.10], [2.10, 1.82, 1.62, 1.45])
        base_tau = interp_table(r_over_d, [0.015, 0.03, 0.05, 0.10], [1.65, 1.48, 1.35, 1.25])
        step_scale = interp_table(d_ratio, [1.05, 1.20, 1.50], [0.92, 1.00, 1.08])
        mat_scale = interp_table(float(sigma_b_MPa), _SIGMA_B_AXIS, [0.94, 0.98, 1.02, 1.05, 1.10, 1.14])
        k_sig = base_sig * step_scale * mat_scale
        k_tau = base_tau * step_scale * (0.5 + 0.5 * mat_scale)
        k_sig_eps = k_sig / eps_sigma
        k_tau_eps = k_tau / eps_tau
        src = "濮良贵《机械设计》第10版 附表3-1~3-3 (轴肩圆角应力集中)"
    elif section_type == "press_fit":
        fit_mult = 1.05 if str(fit_class).lower().startswith("n") else 1.0
        k_sig_eps = interp_table(float(sigma_b_MPa), _SIGMA_B_AXIS, _PRESS_KSIGMA_OVER_EPS) * fit_mult
        k_tau_eps = interp_table(float(sigma_b_MPa), _SIGMA_B_AXIS, _PRESS_KTAU_OVER_EPS) * fit_mult
        src = "濮良贵《机械设计》第10版 附表3-6 (过盈配合 k6/n6 应力集中)"
    else:
        raise ValueError(f"Unsupported fatigue section_type: {section_type}")

    return {
        "section_type": section_type,
        "k_sigma_over_eps": round(k_sig_eps, 4),
        "k_tau_over_eps": round(k_tau_eps, 4),
        "eps_sigma": round(eps_sigma, 4),
        "eps_tau": round(eps_tau, 4),
        "beta": round(beta, 4),
        "psi_sigma": 0.10,
        "psi_tau": 0.05,
        "source": src,
    }
