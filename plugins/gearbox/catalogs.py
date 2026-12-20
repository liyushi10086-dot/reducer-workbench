"""Standard mechanical engineering catalogs for the gearbox design plugin."""
from __future__ import annotations

from typing import Any


# YE3 Series Three-Phase Asynchronous Motors (GB/T 28575 / 吴宗泽《机械设计课程设计手册》)
YE3_MOTORS: list[dict[str, Any]] = [
    {"model": "YE3-80M1-4", "power_kw": 0.55, "sync_rpm": 1500, "full_load_rpm": 1400, "poles": 4, "shaft_d_mm": 19, "shaft_len_mm": 40, "center_h_mm": 80},
    {"model": "YE3-80M2-4", "power_kw": 0.75, "sync_rpm": 1500, "full_load_rpm": 1400, "poles": 4, "shaft_d_mm": 19, "shaft_len_mm": 40, "center_h_mm": 80},
    {"model": "YE3-90S-4", "power_kw": 1.1, "sync_rpm": 1500, "full_load_rpm": 1420, "poles": 4, "shaft_d_mm": 24, "shaft_len_mm": 50, "center_h_mm": 90},
    {"model": "YE3-90L-4", "power_kw": 1.5, "sync_rpm": 1500, "full_load_rpm": 1420, "poles": 4, "shaft_d_mm": 24, "shaft_len_mm": 50, "center_h_mm": 90},
    {"model": "YE3-100L1-4", "power_kw": 2.2, "sync_rpm": 1500, "full_load_rpm": 1430, "poles": 4, "shaft_d_mm": 28, "shaft_len_mm": 60, "center_h_mm": 100},
    {"model": "YE3-100L2-4", "power_kw": 3.0, "sync_rpm": 1500, "full_load_rpm": 1430, "poles": 4, "shaft_d_mm": 28, "shaft_len_mm": 60, "center_h_mm": 100},
    {"model": "YE3-112M-4", "power_kw": 4.0, "sync_rpm": 1500, "full_load_rpm": 1440, "poles": 4, "shaft_d_mm": 28, "shaft_len_mm": 60, "center_h_mm": 112},
    {"model": "YE3-132S-4", "power_kw": 5.5, "sync_rpm": 1500, "full_load_rpm": 1440, "poles": 4, "shaft_d_mm": 38, "shaft_len_mm": 80, "center_h_mm": 132},
    {"model": "YE3-132M-4", "power_kw": 7.5, "sync_rpm": 1500, "full_load_rpm": 1440, "poles": 4, "shaft_d_mm": 38, "shaft_len_mm": 80, "center_h_mm": 132},
    {"model": "YE3-160M-4", "power_kw": 11.0, "sync_rpm": 1500, "full_load_rpm": 1460, "poles": 4, "shaft_d_mm": 42, "shaft_len_mm": 110, "center_h_mm": 160},
    {"model": "YE3-160L-4", "power_kw": 15.0, "sync_rpm": 1500, "full_load_rpm": 1460, "poles": 4, "shaft_d_mm": 42, "shaft_len_mm": 110, "center_h_mm": 160},
    {"model": "YE3-180M-4", "power_kw": 18.5, "sync_rpm": 1500, "full_load_rpm": 1470, "poles": 4, "shaft_d_mm": 48, "shaft_len_mm": 110, "center_h_mm": 180},
    {"model": "YE3-180L-4", "power_kw": 22.0, "sync_rpm": 1500, "full_load_rpm": 1470, "poles": 4, "shaft_d_mm": 48, "shaft_len_mm": 110, "center_h_mm": 180},
    {"model": "YE3-200L-4", "power_kw": 30.0, "sync_rpm": 1500, "full_load_rpm": 1470, "poles": 4, "shaft_d_mm": 55, "shaft_len_mm": 110, "center_h_mm": 200},
    # 6-pole (1000 rpm sync)
    {"model": "YE3-100L-6", "power_kw": 1.5, "sync_rpm": 1000, "full_load_rpm": 940, "poles": 6, "shaft_d_mm": 28, "shaft_len_mm": 60, "center_h_mm": 100},
    {"model": "YE3-112M-6", "power_kw": 2.2, "sync_rpm": 1000, "full_load_rpm": 950, "poles": 6, "shaft_d_mm": 28, "shaft_len_mm": 60, "center_h_mm": 112},
    {"model": "YE3-132S-6", "power_kw": 3.0, "sync_rpm": 1000, "full_load_rpm": 960, "poles": 6, "shaft_d_mm": 38, "shaft_len_mm": 80, "center_h_mm": 132},
    {"model": "YE3-132M1-6", "power_kw": 4.0, "sync_rpm": 1000, "full_load_rpm": 960, "poles": 6, "shaft_d_mm": 38, "shaft_len_mm": 80, "center_h_mm": 132},
    {"model": "YE3-132M2-6", "power_kw": 5.5, "sync_rpm": 1000, "full_load_rpm": 960, "poles": 6, "shaft_d_mm": 38, "shaft_len_mm": 80, "center_h_mm": 132},
    {"model": "YE3-160M-6", "power_kw": 7.5, "sync_rpm": 1000, "full_load_rpm": 970, "poles": 6, "shaft_d_mm": 42, "shaft_len_mm": 110, "center_h_mm": 160},
    {"model": "YE3-160L-6", "power_kw": 11.0, "sync_rpm": 1000, "full_load_rpm": 970, "poles": 6, "shaft_d_mm": 42, "shaft_len_mm": 110, "center_h_mm": 160},
]

# GB/T 1357-2008 Standard Modules (mm) - First Series preferred
GB_MODULES_PRIMARY: list[float] = [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0]
GB_MODULES_ALL: list[float] = [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0]

# Gear & Shaft Steels (濮良贵《机械设计》第10版 表10-1, 表15-1)
GEAR_STEELS: dict[str, dict[str, Any]] = {
    "45钢_调质": {
        "material": "45钢",
        "heat_treatment": "调质",
        "hbw": 240,
        "sigma_Hlim_MPa": 580.0,
        "sigma_Flim_MPa": 380.0,
        "sigma_b_MPa": 650.0,
        "sigma_s_MPa": 355.0,
        "sigma_minus1_MPa": 275.0,
        "allowable_bending_MPa": 60.0,
    },
    "45钢_正火": {
        "material": "45钢",
        "heat_treatment": "正火",
        "hbw": 195,
        "sigma_Hlim_MPa": 510.0,
        "sigma_Flim_MPa": 340.0,
        "sigma_b_MPa": 590.0,
        "sigma_s_MPa": 295.0,
        "sigma_minus1_MPa": 245.0,
        "allowable_bending_MPa": 55.0,
    },
    "40Cr_调质": {
        "material": "40Cr",
        "heat_treatment": "调质",
        "hbw": 265,
        "sigma_Hlim_MPa": 650.0,
        "sigma_Flim_MPa": 460.0,
        "sigma_b_MPa": 750.0,
        "sigma_s_MPa": 550.0,
        "sigma_minus1_MPa": 350.0,
        "allowable_bending_MPa": 70.0,
    },
    "20CrMnTi_渗碳淬火": {
        "material": "20CrMnTi",
        "heat_treatment": "渗碳淬火 (58-62 HRC)",
        "hbw": 600,
        "sigma_Hlim_MPa": 1400.0,
        "sigma_Flim_MPa": 850.0,
        "sigma_b_MPa": 1100.0,
        "sigma_s_MPa": 850.0,
        "sigma_minus1_MPa": 480.0,
        "allowable_bending_MPa": 85.0,
    },
}

# GB/T 276 Deep Groove Ball Bearings (6205..6215, 6305..6315)
DEEP_GROOVE_BALL_BEARINGS: list[dict[str, Any]] = [
    {"designation": "6205", "type": "deep_groove_ball", "d_mm": 25, "D_mm": 52, "B_mm": 15, "Cr_kN": 14.0, "C0r_kN": 7.85, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6206", "type": "deep_groove_ball", "d_mm": 30, "D_mm": 62, "B_mm": 16, "Cr_kN": 19.5, "C0r_kN": 11.3, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6207", "type": "deep_groove_ball", "d_mm": 35, "D_mm": 72, "B_mm": 17, "Cr_kN": 25.7, "C0r_kN": 15.3, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6208", "type": "deep_groove_ball", "d_mm": 40, "D_mm": 80, "B_mm": 18, "Cr_kN": 29.1, "C0r_kN": 17.8, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6209", "type": "deep_groove_ball", "d_mm": 45, "D_mm": 85, "B_mm": 19, "Cr_kN": 32.7, "C0r_kN": 20.3, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6210", "type": "deep_groove_ball", "d_mm": 50, "D_mm": 90, "B_mm": 20, "Cr_kN": 35.1, "C0r_kN": 23.2, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6211", "type": "deep_groove_ball", "d_mm": 55, "D_mm": 100, "B_mm": 21, "Cr_kN": 43.4, "C0r_kN": 29.2, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6212", "type": "deep_groove_ball", "d_mm": 60, "D_mm": 110, "B_mm": 22, "Cr_kN": 52.4, "C0r_kN": 36.2, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6213", "type": "deep_groove_ball", "d_mm": 65, "D_mm": 120, "B_mm": 23, "Cr_kN": 57.2, "C0r_kN": 40.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6214", "type": "deep_groove_ball", "d_mm": 70, "D_mm": 125, "B_mm": 24, "Cr_kN": 62.2, "C0r_kN": 44.1, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6215", "type": "deep_groove_ball", "d_mm": 75, "D_mm": 130, "B_mm": 25, "Cr_kN": 66.0, "C0r_kN": 49.5, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6216", "type": "deep_groove_ball", "d_mm": 80, "D_mm": 140, "B_mm": 26, "Cr_kN": 72.8, "C0r_kN": 53.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6305", "type": "deep_groove_ball", "d_mm": 25, "D_mm": 62, "B_mm": 17, "Cr_kN": 20.6, "C0r_kN": 11.2, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6306", "type": "deep_groove_ball", "d_mm": 30, "D_mm": 72, "B_mm": 19, "Cr_kN": 26.7, "C0r_kN": 15.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6307", "type": "deep_groove_ball", "d_mm": 35, "D_mm": 80, "B_mm": 21, "Cr_kN": 33.4, "C0r_kN": 19.3, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6308", "type": "deep_groove_ball", "d_mm": 40, "D_mm": 90, "B_mm": 23, "Cr_kN": 40.7, "C0r_kN": 24.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6309", "type": "deep_groove_ball", "d_mm": 45, "D_mm": 100, "B_mm": 25, "Cr_kN": 52.8, "C0r_kN": 31.8, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6310", "type": "deep_groove_ball", "d_mm": 50, "D_mm": 110, "B_mm": 27, "Cr_kN": 61.8, "C0r_kN": 38.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6311", "type": "deep_groove_ball", "d_mm": 55, "D_mm": 120, "B_mm": 29, "Cr_kN": 71.5, "C0r_kN": 44.7, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6312", "type": "deep_groove_ball", "d_mm": 60, "D_mm": 130, "B_mm": 31, "Cr_kN": 81.9, "C0r_kN": 52.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6313", "type": "deep_groove_ball", "d_mm": 65, "D_mm": 140, "B_mm": 33, "Cr_kN": 92.6, "C0r_kN": 59.7, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6314", "type": "deep_groove_ball", "d_mm": 70, "D_mm": 150, "B_mm": 35, "Cr_kN": 104.0, "C0r_kN": 68.0, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6315", "type": "deep_groove_ball", "d_mm": 75, "D_mm": 160, "B_mm": 37, "Cr_kN": 113.0, "C0r_kN": 76.8, "e": 0.22, "X": 0.56, "Y": 1.4},
    {"designation": "6316", "type": "deep_groove_ball", "d_mm": 80, "D_mm": 170, "B_mm": 39, "Cr_kN": 123.0, "C0r_kN": 86.5, "e": 0.22, "X": 0.56, "Y": 1.4},
]

# GB/T 297 Tapered Roller Bearings (30205..30215)
TAPERED_ROLLER_BEARINGS: list[dict[str, Any]] = [
    {"designation": "30205", "type": "tapered_roller", "d_mm": 25, "D_mm": 52, "B_mm": 16.25, "Cr_kN": 30.8, "C0r_kN": 33.0, "e": 0.37, "X": 0.4, "Y": 1.60, "Y0": 0.9},
    {"designation": "30206", "type": "tapered_roller", "d_mm": 30, "D_mm": 62, "B_mm": 17.25, "Cr_kN": 40.5, "C0r_kN": 44.0, "e": 0.37, "X": 0.4, "Y": 1.60, "Y0": 0.9},
    {"designation": "30207", "type": "tapered_roller", "d_mm": 35, "D_mm": 72, "B_mm": 18.25, "Cr_kN": 51.5, "C0r_kN": 56.0, "e": 0.37, "X": 0.4, "Y": 1.60, "Y0": 0.9},
    {"designation": "30208", "type": "tapered_roller", "d_mm": 40, "D_mm": 80, "B_mm": 19.75, "Cr_kN": 61.5, "C0r_kN": 68.0, "e": 0.37, "X": 0.4, "Y": 1.60, "Y0": 0.9},
    {"designation": "30209", "type": "tapered_roller", "d_mm": 45, "D_mm": 85, "B_mm": 20.75, "Cr_kN": 67.5, "C0r_kN": 78.5, "e": 0.40, "X": 0.4, "Y": 1.48, "Y0": 0.8},
    {"designation": "30210", "type": "tapered_roller", "d_mm": 50, "D_mm": 90, "B_mm": 21.75, "Cr_kN": 75.5, "C0r_kN": 91.5, "e": 0.42, "X": 0.4, "Y": 1.43, "Y0": 0.8},
    {"designation": "30211", "type": "tapered_roller", "d_mm": 55, "D_mm": 100, "B_mm": 22.75, "Cr_kN": 93.0, "C0r_kN": 111.0, "e": 0.40, "X": 0.4, "Y": 1.48, "Y0": 0.8},
    {"designation": "30212", "type": "tapered_roller", "d_mm": 60, "D_mm": 110, "B_mm": 23.75, "Cr_kN": 105.0, "C0r_kN": 127.0, "e": 0.40, "X": 0.4, "Y": 1.48, "Y0": 0.8},
    {"designation": "30213", "type": "tapered_roller", "d_mm": 65, "D_mm": 120, "B_mm": 24.75, "Cr_kN": 119.0, "C0r_kN": 146.0, "e": 0.40, "X": 0.4, "Y": 1.48, "Y0": 0.8},
    {"designation": "30214", "type": "tapered_roller", "d_mm": 70, "D_mm": 125, "B_mm": 26.25, "Cr_kN": 131.0, "C0r_kN": 162.0, "e": 0.42, "X": 0.4, "Y": 1.43, "Y0": 0.8},
    {"designation": "30215", "type": "tapered_roller", "d_mm": 75, "D_mm": 130, "B_mm": 27.25, "Cr_kN": 139.0, "C0r_kN": 176.0, "e": 0.44, "X": 0.4, "Y": 1.38, "Y0": 0.8},
    {"designation": "30216", "type": "tapered_roller", "d_mm": 80, "D_mm": 140, "B_mm": 28.25, "Cr_kN": 155.0, "C0r_kN": 193.0, "e": 0.42, "X": 0.4, "Y": 1.43, "Y0": 0.8},
    # Heavy series GB/T 297 (30305..30315)
    {"designation": "30305", "type": "tapered_roller", "d_mm": 25, "D_mm": 62, "B_mm": 18.25, "Cr_kN": 44.0, "C0r_kN": 43.0, "e": 0.30, "X": 0.4, "Y": 2.00, "Y0": 1.1},
    {"designation": "30306", "type": "tapered_roller", "d_mm": 30, "D_mm": 72, "B_mm": 20.75, "Cr_kN": 56.0, "C0r_kN": 56.0, "e": 0.31, "X": 0.4, "Y": 1.90, "Y0": 1.1},
    {"designation": "30307", "type": "tapered_roller", "d_mm": 35, "D_mm": 80, "B_mm": 22.75, "Cr_kN": 72.0, "C0r_kN": 73.5, "e": 0.31, "X": 0.4, "Y": 1.90, "Y0": 1.1},
    {"designation": "30308", "type": "tapered_roller", "d_mm": 40, "D_mm": 90, "B_mm": 25.25, "Cr_kN": 86.5, "C0r_kN": 91.5, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30309", "type": "tapered_roller", "d_mm": 45, "D_mm": 100, "B_mm": 27.25, "Cr_kN": 106.0, "C0r_kN": 114.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30310", "type": "tapered_roller", "d_mm": 50, "D_mm": 110, "B_mm": 29.25, "Cr_kN": 124.0, "C0r_kN": 134.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30311", "type": "tapered_roller", "d_mm": 55, "D_mm": 120, "B_mm": 31.50, "Cr_kN": 143.0, "C0r_kN": 156.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30312", "type": "tapered_roller", "d_mm": 60, "D_mm": 130, "B_mm": 33.50, "Cr_kN": 168.0, "C0r_kN": 186.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30313", "type": "tapered_roller", "d_mm": 65, "D_mm": 140, "B_mm": 36.00, "Cr_kN": 195.0, "C0r_kN": 220.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30314", "type": "tapered_roller", "d_mm": 70, "D_mm": 150, "B_mm": 38.00, "Cr_kN": 218.0, "C0r_kN": 250.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
    {"designation": "30315", "type": "tapered_roller", "d_mm": 75, "D_mm": 160, "B_mm": 40.00, "Cr_kN": 248.0, "C0r_kN": 285.0, "e": 0.35, "X": 0.4, "Y": 1.74, "Y0": 0.96},
]

for _b in DEEP_GROOVE_BALL_BEARINGS:
    _d = int(_b["d_mm"])
    _b["r_min_mm"] = 1.0 if _d <= 35 else (1.5 if _d <= 65 else 2.0)
    _b["source"] = "GB/T 276-2013"

for _b in TAPERED_ROLLER_BEARINGS:
    _d = int(_b["d_mm"])
    _b["r_min_mm"] = 1.0 if _d <= 35 else (1.5 if _d <= 65 else 2.0)
    _b["source"] = "GB/T 297-2017"

# GB/T 1096 Ordinary Flat Keys (Type A): (d_min_excl, d_max_incl, b, h, t1)
GB_FLAT_KEYS: list[dict[str, Any]] = [
    {"d_min": 12, "d_max": 17, "b_mm": 5, "h_mm": 5, "t1_mm": 3.0},
    {"d_min": 17, "d_max": 22, "b_mm": 6, "h_mm": 6, "t1_mm": 3.5},
    {"d_min": 22, "d_max": 30, "b_mm": 8, "h_mm": 7, "t1_mm": 4.0},
    {"d_min": 30, "d_max": 38, "b_mm": 10, "h_mm": 8, "t1_mm": 5.0},
    {"d_min": 38, "d_max": 44, "b_mm": 12, "h_mm": 8, "t1_mm": 5.0},
    {"d_min": 44, "d_max": 50, "b_mm": 14, "h_mm": 9, "t1_mm": 5.5},
    {"d_min": 50, "d_max": 58, "b_mm": 16, "h_mm": 10, "t1_mm": 6.0},
    {"d_min": 58, "d_max": 65, "b_mm": 18, "h_mm": 11, "t1_mm": 7.0},
    {"d_min": 65, "d_max": 75, "b_mm": 20, "h_mm": 12, "t1_mm": 7.5},
    {"d_min": 75, "d_max": 85, "b_mm": 22, "h_mm": 14, "t1_mm": 9.0},
    {"d_min": 85, "d_max": 95, "b_mm": 25, "h_mm": 14, "t1_mm": 9.0},
]

STANDARD_KEY_LENGTHS_MM: list[int] = [14, 16, 18, 20, 22, 25, 28, 32, 36, 40, 45, 50, 56, 63, 70, 80, 90, 100, 110, 125]

# GB/T 5014 LX Series & GB/T 4323 LT Series Flexible Couplings
COUPLINGS_CATALOG: list[dict[str, Any]] = [
    {"model": "LX1", "standard": "GB/T 5014", "nominal_torque_Nm": 180.0, "max_rpm": 5000, "d_min_mm": 16, "d_max_mm": 32, "D_mm": 95, "L_mm": 112},
    {"model": "LX2", "standard": "GB/T 5014", "nominal_torque_Nm": 315.0, "max_rpm": 4000, "d_min_mm": 20, "d_max_mm": 40, "D_mm": 115, "L_mm": 142},
    {"model": "LX3", "standard": "GB/T 5014", "nominal_torque_Nm": 560.0, "max_rpm": 3600, "d_min_mm": 28, "d_max_mm": 50, "D_mm": 140, "L_mm": 166},
    {"model": "LX4", "standard": "GB/T 5014", "nominal_torque_Nm": 1000.0, "max_rpm": 3000, "d_min_mm": 35, "d_max_mm": 63, "D_mm": 170, "L_mm": 224},
    {"model": "LX5", "standard": "GB/T 5014", "nominal_torque_Nm": 1600.0, "max_rpm": 2500, "d_min_mm": 45, "d_max_mm": 75, "D_mm": 195, "L_mm": 254},
    {"model": "LX6", "standard": "GB/T 5014", "nominal_torque_Nm": 2500.0, "max_rpm": 2200, "d_min_mm": 50, "d_max_mm": 90, "D_mm": 225, "L_mm": 284},
    {"model": "LX7", "standard": "GB/T 5014", "nominal_torque_Nm": 4000.0, "max_rpm": 1900, "d_min_mm": 60, "d_max_mm": 100, "D_mm": 260, "L_mm": 314},
    {"model": "LT4", "standard": "GB/T 4323", "nominal_torque_Nm": 250.0, "max_rpm": 4200, "d_min_mm": 18, "d_max_mm": 38, "D_mm": 115, "L_mm": 135},
    {"model": "LT5", "standard": "GB/T 4323", "nominal_torque_Nm": 500.0, "max_rpm": 3800, "d_min_mm": 25, "d_max_mm": 48, "D_mm": 140, "L_mm": 165},
    {"model": "LT6", "standard": "GB/T 4323", "nominal_torque_Nm": 710.0, "max_rpm": 3400, "d_min_mm": 30, "d_max_mm": 55, "D_mm": 150, "L_mm": 175},
    {"model": "LT7", "standard": "GB/T 4323", "nominal_torque_Nm": 1250.0, "max_rpm": 3000, "d_min_mm": 38, "d_max_mm": 65, "D_mm": 170, "L_mm": 220},
    {"model": "LT8", "standard": "GB/T 4323", "nominal_torque_Nm": 2000.0, "max_rpm": 2600, "d_min_mm": 45, "d_max_mm": 75, "D_mm": 190, "L_mm": 250},
    {"model": "LT9", "standard": "GB/T 4323", "nominal_torque_Nm": 3150.0, "max_rpm": 2200, "d_min_mm": 55, "d_max_mm": 90, "D_mm": 220, "L_mm": 280},
]

# ISO VG Gear Oils (GB/T 5903 L-CKC)
ISO_VG_OILS: list[dict[str, Any]] = [
    {"grade": "ISO VG 100 (L-CKC 100)", "viscosity_40C_cSt": 100, "v_min_ms": 10.0, "v_max_ms": 20.0},
    {"grade": "ISO VG 150 (L-CKC 150)", "viscosity_40C_cSt": 150, "v_min_ms": 5.0, "v_max_ms": 12.0},
    {"grade": "ISO VG 220 (L-CKC 220)", "viscosity_40C_cSt": 220, "v_min_ms": 2.5, "v_max_ms": 6.0},
    {"grade": "ISO VG 320 (L-CKC 320)", "viscosity_40C_cSt": 320, "v_min_ms": 1.0, "v_max_ms": 3.0},
    {"grade": "ISO VG 460 (L-CKC 460)", "viscosity_40C_cSt": 460, "v_min_ms": 0.0, "v_max_ms": 1.2},
]


def lookup_flat_key(shaft_d_mm: float) -> dict[str, Any]:
    """Return GB/T 1096 flat key dimensions for a given shaft diameter."""
    for row in GB_FLAT_KEYS:
        if row["d_min"] < shaft_d_mm <= row["d_max"]:
            return dict(row)
    if shaft_d_mm <= GB_FLAT_KEYS[0]["d_min"]:
        return dict(GB_FLAT_KEYS[0])
    return dict(GB_FLAT_KEYS[-1])


def select_standard_key_length(hub_len_mm: float) -> int:
    """Select standard GB/T 1096 key length L = hub_len - (5..10) mm."""
    target = max(14.0, hub_len_mm - 6.0)
    candidates = [l for l in STANDARD_KEY_LENGTHS_MM if l <= target]
    return candidates[-1] if candidates else STANDARD_KEY_LENGTHS_MM[0]
