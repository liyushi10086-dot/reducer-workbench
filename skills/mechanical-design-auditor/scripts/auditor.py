"""Independent 10-Domain Mechanical Design Auditor (mechanical-design-auditor).

STRICT INDEPENDENCE: ZERO imports from plugins.gearbox, core.*, or skills/mechanical-design/scripts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal, DecimalException
from pathlib import Path
from typing import Any

import ezdxf
import pymupdf as fitz
from docx import Document

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from independent_formulas import (
    check_beam_equilibrium,
    check_bearing_life_and_static,
    check_flat_key_crushing,
    check_gb1800_fit,
    check_gear_geometry_and_forces,
    check_span_wk,
    check_torque,
    check_work_power_and_speed,
    inspect_step_helix_sign,
    root_limit_mm,
)

def _candidate_paths(variable: str, *defaults: Path) -> list[Path]:
    override = os.environ.get(variable)
    return [Path(override).expanduser(), *defaults] if override else list(defaults)


def _find_repo_root() -> Path:
    local = SCRIPT_DIR.parents[2]
    workspace = Path.home() / ".gemini/antigravity/scratch/AutoLabStudio"
    for root in _candidate_paths("AUTOLAB_ROOT", local, workspace):
        if ((root / "training/templates/TEMPLATE_SPEC.json").is_file()
                and (root / "core/modeling_engine/nx_readback.py").is_file()):
            return root.resolve()
    return local


REPO_ROOT = _find_repo_root()
TEMPLATE_SPEC_PATH = REPO_ROOT / "training/templates/TEMPLATE_SPEC.json"
NX_READBACK_JOURNAL = REPO_ROOT / "core/modeling_engine/nx_readback.py"
_ACCORE_PATHS = _candidate_paths(
    "AUTOLAB_ACCORE",
    Path(r"C:\Program Files\Autodesk\AutoCAD 2018\accoreconsole.exe"),
    Path(r"E:\CAD2018\AutoCAD 2018\accoreconsole.exe"),
)
ACCORE_EXE = next((p for p in _ACCORE_PATHS if p.is_file()), _ACCORE_PATHS[0])

DOMAIN_WEIGHTS: dict[str, float] = {
    "D1_task_coverage": 8.0,
    "D2_independent_calc": 14.0,
    "D3_strength_fatigue_life": 14.0,
    "D4_gear_hand_forces": 8.0,
    "D5_nx_readback_constraints": 12.0,
    "D6_motion_tolerance_disassembly": 10.0,
    "D7_cad_drawing_standards": 10.0,
    "D8_drawing_3d_bom_consistency": 8.0,
    "D9_report_consistency": 8.0,
    "D10_deliverables_integrity": 8.0,
}


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _ka_matches(value: Any, expected: Any, *, exact: bool = False) -> bool:
    # Decimal keeps both endpoints of the ±0.001 interval inclusive.
    try:
        actual, target = Decimal(str(value)), Decimal(str(expected))
        if not actual.is_finite() or not target.is_finite():
            return False
        return actual == target if exact else abs(actual - target) <= Decimal("0.001")
    except DecimalException:
        return False


def _docx_ka_values(doc: Any) -> list[str]:
    values = []
    for table in doc.tables:
        if not table.rows or "V带参数" not in re.sub(r"\s+", "", table.cell(0, 0).text):
            continue
        for row in table.rows:
            cells = row.cells
            if cells and "工况系数" in cells[0].text and "KA" in cells[0].text:
                values.append(cells[1].text.strip() if len(cells) >= 2 else "")
    return values


def _pdf_ka_values(pdf: fitz.Document) -> list[str]:
    # PyMuPDF normally emits the label and its value on separate lines in the
    # same row block. Never join unrelated rows, tables or pages to find a value.
    values = []
    for page in pdf:
        for block in page.get_text("blocks"):
            text = block[4]
            for label in re.finditer(r"工况系数[ \t]*(?:\r?\n[ \t]*)?KA\b", text):
                match = re.match(r"[ \t]{0,12}(?:[=:：][ \t]{0,8})?(?:\r?\n[ \t]{0,12})?(\S{1,32})(?=\s|$)",
                                 text[label.end():])
                values.append(match.group(1) if match else "")
    return values


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_nx_run_journal() -> Path | None:
    for root in _candidate_paths("UGII_BASE_DIR", Path(r"C:\Program Files\Siemens\NX 12.0"),
                                 Path(r"E:\Program Files\Siemens\NX 12.0")):
        journal = root / "NXBIN/run_journal.exe"
        if journal.is_file():
            return journal
    return None


def _build_nx_env(journal: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    journal = journal or _find_nx_run_journal()
    if journal is None:
        return env
    ugii_bin = str(journal.parent)
    env["UGII_BASE_DIR"] = str(journal.parents[1])
    env["UGII_ROOT_DIR"] = ugii_bin + os.sep
    env["UGII_BIN_DIR"] = ugii_bin
    env["PATH"] = ugii_bin + os.pathsep + env.get("PATH", "")
    return env


class AuditRecorder:
    def __init__(self) -> None:
        self.findings: list[dict[str, Any]] = []
        self.domain_checks: dict[str, list[bool]] = {k: [] for k in DOMAIN_WEIGHTS}

    def check(
        self,
        domain: str,
        check_id: str,
        passed: bool,
        *,
        severity: str = "critical",
        message: str = "",
        evidence: Any = None,
        repair_hint: str = "",
    ) -> bool:
        self.domain_checks[domain].append(bool(passed))
        if not passed:
            self.findings.append({
                "domain": domain,
                "check_id": check_id,
                "severity": severity,
                "message": message or f"{check_id} failed",
                "evidence": evidence,
                "repair_hint": repair_hint,
            })
        return bool(passed)


def _dxfout_from_dwg(dwg_path: Path, work_dir: Path) -> tuple[ezdxf.document.Drawing | None, str | None]:
    if not ACCORE_EXE.is_file():
        return None, "accoreconsole.exe_missing"
    work_dir.mkdir(parents=True, exist_ok=True)
    in_dwg = work_dir / "audit_in.dwg"
    out_dxf = work_dir / "audit_out.dxf"
    scr = work_dir / "audit.scr"
    if out_dxf.exists():
        out_dxf.unlink()
    shutil.copy2(dwg_path, in_dwg)
    scr.write_text(f'_.DXFOUT\n"{out_dxf}"\n16\n_.QUIT\n_Y\n', encoding="ascii")
    proc = subprocess.run(
        [str(ACCORE_EXE), "/i", str(in_dwg), "/s", str(scr), "/l", "en-US"],
        cwd=work_dir, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0 or not out_dxf.exists():
        return None, f"accoreconsole_failed_rc_{proc.returncode}"
    return ezdxf.readfile(str(out_dxf)), None


def run_audit(
    case_dir: Path,
    *,
    task_file: Path | None = None,
    skip_nx_rerun: bool = False,
    skip_dwg_rerun: bool = False,
) -> dict[str, Any]:
    case = Path(case_dir).resolve()
    rec = AuditRecorder()

    # Load core artifacts safely
    req_jsons = ["input.json", "engineering.json", "bom.json", "gate.json", "cad/gearbox_cad_spec.json"]
    loaded: dict[str, Any] = {}
    for rel in req_jsons:
        p = case / rel
        if p.is_file():
            try:
                loaded[rel] = _read_json(p)
            except Exception as exc:
                loaded[rel] = {"_parse_error": str(exc)}
        else:
            loaded[rel] = None

    inp_doc = loaded["input.json"] or {}
    eng = loaded["engineering.json"] or {}
    bom = loaded["bom.json"] or []
    gate = loaded["gate.json"] or {}
    cad = loaded["cad/gearbox_cad_spec.json"] or {}

    mods = eng.get("modules", {}) if isinstance(eng, dict) else {}

    def msum(mid: str) -> dict[str, Any]:
        m = mods.get(mid, {})
        return m.get("summary", {}) if isinstance(m, dict) else {}

    m01 = msum("M01_motor_selection")
    m02 = msum("M02_total_ratio")
    m03 = msum("M03_ratio_allocation")
    m04 = msum("M04_shaft_powers")
    m05 = msum("M05_shaft_speeds")
    m06 = msum("M06_shaft_torques")
    m07 = msum("M07_gear_material")
    m08 = msum("M08_gear_geometry")
    m09 = msum("M09_contact_fatigue")
    m10 = msum("M10_bending_fatigue")
    m11 = msum("M11_shaft_design")
    m12 = msum("M12_shaft_loads_plots")
    m13 = msum("M13_shaft_strength")
    m14 = msum("M14_bearing_selection")
    m15 = msum("M15_bearing_life")
    m16 = msum("M16_flat_keys")
    m17 = msum("M17_coupling_selection")
    m18 = msum("M18_housing_design")
    m19 = msum("M19_lubrication_sealing")

    # =========================================================================
    # D1: task_coverage (8 pts)
    # =========================================================================
    d1 = "D1_task_coverage"
    eng_inputs = eng.get("inputs", {})
    raw_inputs = inp_doc.get("inputs", {}) if isinstance(inp_doc, dict) else {}
    rec.check(d1, "D1_inputs_present", bool(eng_inputs and raw_inputs), message="Missing inputs in input.json or engineering.json")
    for k in ("pinion_material", "gear_material", "shaft_material", "gear_type", "service_life_h"):
        rec.check(d1, f"D1_input_match_{k}", eng_inputs.get(k) == raw_inputs.get(k),
                  message=f"Input {k} mismatch between input.json and engineering.json",
                  evidence={"input": raw_inputs.get(k), "eng": eng_inputs.get(k)})

    # Motor margin & speed error
    motor_kw = float(m01.get("motor", {}).get("power_kw", 0.0) or 0.0)
    p_d_kw = float(m01.get("P_d_kW", 0.0) or 0.0)
    rec.check(d1, "D1_motor_power_margin", motor_kw >= p_d_kw > 0.0,
              message="Selected motor power < required P_d", evidence={"motor_kW": motor_kw, "P_d_kW": p_d_kw})

    limit_spd = float((inp_doc.get("limits") or {}).get("speed_error_pct", 5.0))
    n_w = float(m01.get("n_w_rpm", 0.0) or 0.0)
    n_3 = float(m05.get("n_III", 0.0) or 0.0)
    spd_err = abs(n_3 / max(1e-9, n_w) - 1.0) * 100.0 if n_w > 0 else 999.0
    rec.check(d1, "D1_speed_error_limit", spd_err <= limit_spd,
              message=f"Output speed error {spd_err:.3f}% > {limit_spd}%", evidence={"spd_err": spd_err, "limit": limit_spd})

    limit_csum = (inp_doc.get("limits") or {}).get("center_sum_mm")
    if limit_csum is not None:
        a_sum = float(m08.get("stage1", {}).get("a_mm", 0.0) or 0.0) + float(m08.get("stage2", {}).get("a_mm", 0.0) or 0.0)
        rec.check(d1, "D1_center_sum_limit", a_sum <= float(limit_csum) + 0.05,
                  message=f"Center distance sum {a_sum:.2f} > limit {limit_csum} mm",
                  evidence={"a_sum": round(a_sum, 2), "limit": float(limit_csum)})

    delta_hbw = float(m07.get("delta_HBW", 0.0) or 0.0)
    rec.check(d1, "D1_hardness_delta", delta_hbw >= 30.0,
              message="Pinion-gear hardness delta < 30 HBW", evidence={"delta_HBW": delta_hbw})

    school_rep = _read_json(case / "school_requirements_report.json") if (case / "school_requirements_report.json").is_file() else {}
    rec.check(d1, "D1_school_requirements", bool(school_rep.get("passed")),
              message="School requirements report missing or failed")

    if task_file and task_file.is_file():
        t_txt = task_file.read_text(encoding="utf-8", errors="ignore")
        if "belt_force_N" in eng_inputs:
            check_force = float(eng_inputs["belt_force_N"])
            mut_ok = True
            imp_p = case / "impact_propagation.json"
            if imp_p.is_file():
                imp = _read_json(imp_p)
                f_ch = (imp.get("changes") or {}).get("belt_force_N")
                if isinstance(f_ch, dict) and "old" in f_ch and "new" in f_ch:
                    mut_ok = math.isclose(check_force, float(f_ch["new"]), rel_tol=1e-4, abs_tol=0.1)
                    check_force = float(f_ch["old"])
            f_val = str(int(round(check_force)))
            rec.check(d1, "D1_task_file_force_check",
                      mut_ok and ((f_val in t_txt) or (str(check_force / 1000.0) in t_txt)),
                      severity="major", message="Task file force value not found verbatim in task text")

    # =========================================================================
    # D2: independent_calc (14 pts)
    # =========================================================================
    d2 = "D2_independent_calc"
    if "belt_force_N" in eng_inputs and "belt_speed_ms" in eng_inputs and "drum_diameter_mm" in eng_inputs:
        pw_exp, nw_exp = check_work_power_and_speed(
            float(eng_inputs["belt_force_N"]), float(eng_inputs["belt_speed_ms"]), float(eng_inputs["drum_diameter_mm"])
        )
        rec.check(d2, "D2_work_power", math.isclose(pw_exp, float(m01.get("P_w_kW", 0.0)), rel_tol=0.005),
                  message="P_w mismatch", evidence={"exp": pw_exp, "act": m01.get("P_w_kW")})
        rec.check(d2, "D2_drum_speed", math.isclose(nw_exp, float(m01.get("n_w_rpm", 0.0)), rel_tol=0.005),
                  message="n_w mismatch", evidence={"exp": nw_exp, "act": m01.get("n_w_rpm")})

    for pk, nk, tk in (("P_I", "n_I", "T_I_Nm"), ("P_II", "n_II", "T_II_Nm"), ("P_III", "n_III", "T_III_Nm")):
        p_v = float(m04.get(pk, 0.0) or 0.0)
        n_v = float(m05.get(nk, 0.0) or 0.0)
        t_v = float(m06.get(tk, 0.0) or 0.0)
        t_exp = check_torque(p_v, n_v)
        rec.check(d2, f"D2_torque_{tk}", math.isclose(t_exp, t_v, rel_tol=0.005),
                  message=f"Torque {tk} != 9550*P/n", evidence={"exp": t_exp, "act": t_v})

    s1 = m08.get("stage1", {})
    s2 = m08.get("stage2", {})
    for idx_st, (st, t_nmm) in enumerate(((s1, float(m06.get("T_I_Nmm", 0.0) or 0.0)), (s2, float(m06.get("T_II_Nmm", 0.0) or 0.0))), 1):
        z1, z2 = int(st.get("z1", 0)), int(st.get("z2", 0))
        mn = float(st.get("mn_mm", 0.0) or 0.0)
        beta = float(st.get("beta_deg", 0.0) or 0.0)
        rec.check(d2, f"D2_coprime_stage{idx_st}", z1 > 0 and z2 > z1 and math.gcd(z1, z2) == 1,
                  message=f"Stage {idx_st} teeth not coprime", evidence={"z1": z1, "z2": z2})
        g_exp = check_gear_geometry_and_forces(z1=z1, z2=z2, mn_mm=mn, beta_deg=beta, T1_Nmm=t_nmm)
        for fk, ek in (("d1_mm", "d1"), ("d2_mm", "d2"), ("da1_mm", "da1"), ("da2_mm", "da2"),
                       ("df1_mm", "df1"), ("df2_mm", "df2"), ("a_mm", "a"),
                       ("Ft_N", "Ft"), ("Fr_N", "Fr"), ("Fa_N", "Fa")):
            act_v = float(st.get(fk, 0.0) or 0.0)
            exp_v = g_exp[ek]
            ok = math.isclose(act_v, exp_v, rel_tol=0.005, abs_tol=0.05)
            rec.check(d2, f"D2_stage{idx_st}_{fk}", ok, message=f"Stage {idx_st} {fk} mismatch",
                      evidence={"exp": exp_v, "act": act_v})
        # Check span Wk
        for side_i, z_g in (("inspection_1", z1), ("inspection_2", z2)):
            insp = st.get(side_i, {})
            if insp and "k_span" in insp and "W_k_mm" in insp:
                wk_exp = check_span_wk(z_g, mn, beta, int(insp["k_span"]))
                rec.check(d2, f"D2_stage{idx_st}_{side_i}_Wk", math.isclose(wk_exp, float(insp["W_k_mm"]), abs_tol=0.02),
                          message=f"Stage {idx_st} {side_i} W_k mismatch", evidence={"exp": wk_exp, "act": insp["W_k_mm"]})

    rec.check(d2, "D2_contact_fatigue_passed", bool(m09.get("passed")), message="M09 contact fatigue failed")
    rec.check(d2, "D2_bending_fatigue_passed", bool(m10.get("passed")), message="M10 bending fatigue failed")

    # =========================================================================
    # D3: strength_fatigue_life (14 pts)
    # =========================================================================
    d3 = "D3_strength_fatigue_life"
    x_bL = float(m11.get("x_bearing_L_mm", 0.0) or 0.0)
    x_bR = float(m11.get("x_bearing_R_mm", 0.0) or 0.0)
    svc_life = float(eng_inputs.get("service_life_h", 15000.0) or 15000.0)

    for sk, pk, nk, tk in (
        ("shaft_I", "P_I", "n_I", "T_I_Nmm"),
        ("shaft_II", "P_II", "n_II", "T_II_Nmm"),
        ("shaft_III", "P_III", "n_III", "T_III_Nmm"),
    ):
        ld = m12.get(sk, {})
        eq_h = check_beam_equilibrium(x_bL=x_bL, x_bR=x_bR, r1=float(ld.get("RH1_N", 0.0)), r2=float(ld.get("RH2_N", 0.0)), loads=ld.get("loads_H", []))
        eq_v = check_beam_equilibrium(x_bL=x_bL, x_bR=x_bR, r1=float(ld.get("RV1_N", 0.0)), r2=float(ld.get("RV2_N", 0.0)), loads=ld.get("loads_V", []))
        rec.check(d3, f"D3_equilibrium_{sk}", eq_h and eq_v, message=f"{sk} static equilibrium violated")

        # Minimum shaft diameter sanity vs torsion formula & cad_spec consistency
        p_kw = float(m04.get(pk, 0.0) or 0.0)
        n_rpm = float(m05.get(nk, 0.0) or 0.0)
        d_min_torsion = 107.0 * ((p_kw / max(1e-6, n_rpm)) ** (1.0 / 3.0))
        d_brg_eng = float(m11.get(sk, {}).get("d_bearing_mm", 0.0) or 0.0)
        d_brg_cad = float((cad.get("bearings", {}).get(sk) or [{}])[0].get("d", 0.0) or 0.0)
        rec.check(d3, f"D3_shaft_dia_sanity_{sk}",
                  d_brg_eng >= max(20.0, 0.85 * d_min_torsion) and d_brg_cad >= max(20.0, 0.85 * d_min_torsion) and math.isclose(d_brg_eng, d_brg_cad, abs_tol=0.05),
                  message=f"{sk} bearing journal diameter {d_brg_eng}/{d_brg_cad} mm below torsion minimum {0.85 * d_min_torsion:.1f} mm or mismatched",
                  evidence={"d_eng": d_brg_eng, "d_cad": d_brg_cad, "d_min_85pct": round(0.85 * d_min_torsion, 2)},
                  repair_hint=f"Increase {sk} bearing journal diameter to >= {math.ceil(max(25.0, d_min_torsion * 1.15) / 5.0) * 5} mm")

        # Multi-section fatigue check
        f_sh = m13.get(sk, {})
        rec.check(d3, f"D3_fatigue_{sk}", bool(f_sh.get("passed")) and float(f_sh.get("S_total", 0.0)) >= 1.5,
                  message=f"{sk} fatigue safety S_total={f_sh.get('S_total')} < 1.5",
                  evidence=f_sh)

        # Independent bearing life L10h & static S0
        brg_sel = m14.get("selected", {}).get(sk, {})
        brg_eval = check_bearing_life_and_static(
            designation=str(brg_sel.get("designation", "")),
            fr1_N=float(ld.get("R1_radial_N", 0.0)),
            fr2_N=float(ld.get("R2_radial_N", 0.0)),
            fa_ext_signed_N=float(ld.get("Fa_net_signed_N", 0.0)),
            n_rpm=n_rpm,
            service_life_h=svc_life,
        )
        rec.check(d3, f"D3_bearing_life_{sk}", bool(brg_eval.get("passed")),
                  message=f"{sk} bearing {brg_sel.get('designation')} independent L10h/S0 failed (req={svc_life} h)",
                  evidence=brg_eval,
                  repair_hint=f"Step up {sk} bearing series or bore diameter")

    # Flat keys independent crushing check
    for kname, kd in m16.get("keys", {}).items():
        sp, ok_k = check_flat_key_crushing(
            T_Nmm=float(kd.get("T_Nmm", 0.0)),
            d_mm=float(kd.get("d_mm", 1.0)),
            l_eff_mm=float(kd.get("l_eff_mm", 1.0)),
            h_mm=float(kd.get("h_mm", 1.0)),
            key_count=int(kd.get("key_count", 1)),
        )
        rec.check(d3, f"D3_flat_key_{kname}", ok_k and bool(kd.get("passed")),
                  message=f"Flat key {kname} crushing stress {sp:.1f} > 110 MPa", evidence={"sigma_p": sp})

    fem = _read_json(case / "fem.json") if (case / "fem.json").is_file() else {}
    rec.check(d3, "D3_fem_beam_passed", bool(fem.get("passed")),
              message="Shaft FEM beam stiffness/strength check failed", evidence=fem.get("checks"))

    # =========================================================================
    # D4: gear_hand_forces (8 pts)
    # =========================================================================
    d4 = "D4_gear_hand_forces"
    gtype = str(m08.get("gear_type", "helical"))
    gears_cad = cad.get("gears", {})
    if gtype == "helical":
        h1 = gears_cad.get("gear_1", {}).get("helix_hand")
        h2 = gears_cad.get("gear_2", {}).get("helix_hand")
        h3 = gears_cad.get("gear_3", {}).get("helix_hand")
        h4 = gears_cad.get("gear_4", {}).get("helix_hand")
        b1 = float(gears_cad.get("gear_1", {}).get("beta_deg", 0.0))
        b2 = float(gears_cad.get("gear_2", {}).get("beta_deg", 0.0))
        b3 = float(gears_cad.get("gear_3", {}).get("beta_deg", 0.0))
        b4 = float(gears_cad.get("gear_4", {}).get("beta_deg", 0.0))
        rec.check(d4, "D4_helical_hand_pairing",
                  (h1 in ("RH", "LH") and h2 in ("RH", "LH") and h1 != h2 and h3 != h4 and h2 == h3),
                  message=f"Helical hand convention invalid: ({h1}, {h2}, {h3}, {h4}); gear_2 and gear_3 must share hand",
                  evidence={"hands": [h1, h2, h3, h4]})
        rec.check(d4, "D4_helical_beta_signs",
                  (b1 * b2 < 0.0) and (b3 * b4 < 0.0) and (b2 * b3 > 0.0),
                  message=f"Signed beta_deg signs inconsistent: ({b1}, {b2}, {b3}, {b4})",
                  evidence={"betas": [b1, b2, b3, b4]})
        # Verify 3D STEP geometry helix direction directly from OCP sections
        step_dir = case / "step_gears"
        if step_dir.is_dir():
            for idx_g in range(1, 5):
                gk = f"gear_{idx_g}"
                stp = step_dir / f"gear_z{idx_g}.stp"
                exp_hand = gears_cad.get(gk, {}).get("helix_hand", "none")
                b_w = float(gears_cad.get(gk, {}).get("b", 40.0))
                z_g = int(gears_cad.get(gk, {}).get("z", 20))
                if stp.is_file():
                    res_h = inspect_step_helix_sign(stp, b_w, z_g)
                    rec.check(d4, f"D4_step_3d_helix_{gk}",
                              bool(res_h.get("ok")) and res_h.get("measured_hand") == exp_hand,
                              message=f"3D STEP {stp.name} measured hand={res_h.get('measured_hand')} != expected {exp_hand}",
                              evidence=res_h)
    else:
        rec.check(d4, "D4_spur_zero_beta",
                  all(abs(float(gears_cad.get(f"gear_{i}", {}).get("beta_deg", 0.0))) < 1e-6 for i in range(1, 5)),
                  message="Spur gears must have beta_deg == 0")

    gf = m08.get("gear_forces", {})
    if gf:
        fx_sum_1 = float(gf.get("gear_1", {}).get("Fx_N", 0.0)) + float(gf.get("gear_2", {}).get("Fx_N", 0.0))
        fx_sum_2 = float(gf.get("gear_3", {}).get("Fx_N", 0.0)) + float(gf.get("gear_4", {}).get("Fx_N", 0.0))
        rec.check(d4, "D4_action_reaction_axial",
                  abs(fx_sum_1) < 1.0 and abs(fx_sum_2) < 1.0,
                  message="Gear mesh axial action-reaction forces do not sum to zero",
                  evidence={"stage1_sum": fx_sum_1, "stage2_sum": fx_sum_2})

    # =========================================================================
    # D5: nx_readback_constraints (12 pts)
    # =========================================================================
    d5 = "D5_nx_readback_constraints"
    cad_dir = case / "cad"
    nx_rep: dict[str, Any] = {}
    if not skip_nx_rerun and (cad_dir / "gearbox_assembly.prt").is_file() and NX_READBACK_JOURNAL.is_file():
        nx_exe = _find_nx_run_journal()
        if nx_exe is not None:
            with tempfile.TemporaryDirectory(prefix="aud_nx_") as td:
                reopen_dir = Path(td) / "cad_copy"
                shutil.copytree(cad_dir, reopen_dir)
                out_json = Path(td) / "nx_audit.json"
                env = _build_nx_env(nx_exe)
                env["AUTOLAB_OUT_DIR"] = str(reopen_dir)
                env["NX_AUDIT"] = str(out_json)
                proc = subprocess.run(
                    [str(nx_exe), str(NX_READBACK_JOURNAL)],
                    cwd=reopen_dir, env=env, capture_output=True, text=True, timeout=240,
                )
                if out_json.is_file():
                    nx_rep = _read_json(out_json)
                else:
                    nx_rep = {"status": "UNVERIFIED", "rc": proc.returncode}
    elif (cad_dir / "interference_report.json").is_file():
        nx_rep = _read_json(cad_dir / "interference_report.json")

    rec.check(d5, "D5_nx_status_pass", nx_rep.get("status") == "PASS",
              message=f"NX readback status={nx_rep.get('status')}", evidence={"status": nx_rep.get("status"), "interfering": nx_rep.get("interfering_pairs")})
    rec.check(d5, "D5_nx_zero_interference", nx_rep.get("interference_count") == 0,
              message=f"NX interference_count={nx_rep.get('interference_count')}", evidence=nx_rep.get("interfering_pairs"))
    rec.check(d5, "D5_nx_22_constraints",
              nx_rep.get("constraints_total") == 22 and nx_rep.get("constraints_solved") == 22 and nx_rep.get("all_constraints_solved") is True,
              message="NX 22 constraints not fully solved",
              evidence={"total": nx_rep.get("constraints_total"), "solved": nx_rep.get("constraints_solved")})
    rec.check(d5, "D5_nx_probes_contacts",
              nx_rep.get("failed_probes") == [] and nx_rep.get("missing_contacts") == [],
              message="NX containment probes or required contacts failed",
              evidence={"failed_probes": nx_rep.get("failed_probes"), "missing_contacts": nx_rep.get("missing_contacts")})
    comp_map = nx_rep.get("components", {})
    asm_places = _read_json(cad_dir / "assembly_placements.json") if (cad_dir / "assembly_placements.json").is_file() else {}
    exp_solids = asm_places.get("expected_solids", {})
    total_keys = sum(int(kd.get("key_count", 1)) for kd in m16.get("keys", {}).values())
    exp_comp_cnt = 44 + total_keys
    exp_solid_cnt = 52 + total_keys
    comp_ok = (
        bool(comp_map)
        and bool(exp_solids)
        and total_keys >= 5
        and comp_map == exp_solids
        and len(comp_map) == exp_comp_cnt
        and sum(comp_map.values()) == exp_solid_cnt
        and comp_map.get("end_caps") == 6
        and all(comp_map.get(f"bearing_s{i}") == 2 for i in (1, 2, 3))
    )
    rec.check(
        d5,
        "D5_nx_expected_comp_solids",
        comp_ok,
        message=f"Unexpected NX component/solid count: {len(comp_map)}/{sum(comp_map.values()) if comp_map else 0} (expected {exp_comp_cnt}/{exp_solid_cnt})",
        evidence={
            "actual_comp": len(comp_map),
            "actual_solids": sum(comp_map.values()) if comp_map else 0,
            "expected_comp": exp_comp_cnt,
            "expected_solids": exp_solid_cnt,
            "total_keys": total_keys,
        },
    )

    # =========================================================================
    # D6: motion_tolerance_disassembly (10 pts)
    # =========================================================================
    d6 = "D6_motion_tolerance_disassembly"
    rot_rep = _read_json(case / "rotation_report.json") if (case / "rotation_report.json").is_file() else {}
    rot_sum = rot_rep.get("summary", {})
    rec.check(d6, "D6_rotation_zero_overlap",
              rot_sum.get("positions", 0) >= 216 and rot_sum.get("max_overlap_mm2", 1) == 0 and float(rot_sum.get("min_gap_mm", 0.0)) > 0.0,
              message="216-phase rotation overlap or zero gap", evidence=rot_sum)

    tol_rep = _read_json(case / "tolerance_and_reliability.json") if (case / "tolerance_and_reliability.json").is_file() else {}
    rec.check(d6, "D6_tolerance_passed", bool(tol_rep.get("passed")),
              message="Tolerance & reliability evaluation failed", evidence=tol_rep.get("failed_checks"))
    fit_items = tol_rep.get("fits", {}).get("items", [])
    rec.check(d6, "D6_gb1800_fits_independent",
              bool(fit_items) and all(check_gb1800_fit(fi) for fi in fit_items),
              message="Independent GB/T 1800.2 fit range violation", evidence=[fi for fi in fit_items if not check_gb1800_fit(fi)])

    # Keyway root wall thickness
    for gk in ("gear_2", "gear_3", "gear_4"):
        g = gears_cad.get(gk, {})
        wall = (float(g.get("df", 0.0)) - root_limit_mm(float(g.get("bore_d", 10.0)))) / 2.0
        min_req = max(2.0, 1.6 * float(g.get("mn", 1.0)))
        rec.check(d6, f"D6_root_wall_{gk}", wall >= min_req,
                  message=f"{gk} root wall {wall:.2f} < {min_req:.2f} mm")

    asm_rev = _read_json(case / "assembly_review.json") if (case / "assembly_review.json").is_file() else {}
    rec.check(d6, "D6_disassembly_paths",
              bool(asm_rev.get("paths")) and not asm_rev.get("failed") and all(float(p["diametral_margin"]) >= 0.0 for p in asm_rev.get("paths", [])),
              message="Disassembly path obstruction detected", evidence=asm_rev.get("failed"))

    # =========================================================================
    # D7: cad_drawing_standards (10 pts) & D8: drawing_3d_bom_consistency (8 pts)
    # =========================================================================
    d7 = "D7_cad_drawing_standards"
    d8 = "D8_drawing_3d_bom_consistency"
    tpl_spec = _read_json(TEMPLATE_SPEC_PATH) if TEMPLATE_SPEC_PATH.is_file() else {"templates": []}
    s5c_dir = case / "drawings_5c"
    s5c_audit = _read_json(s5c_dir / "stage5c_audit.json") if (s5c_dir / "stage5c_audit.json").is_file() else {}
    dwg_rows = s5c_audit.get("rows", [])
    rec.check(d7, "D7_three_stage5c_dwgs", len(dwg_rows) == 3, message="Expected 3 Stage 5C DWG rows")

    dxf_docs: dict[str, tuple[ezdxf.document.Drawing, dict[str, Any]]] = {}
    with tempfile.TemporaryDirectory(prefix="aud_dwg_") as td:
        for idx_r, row in enumerate(dwg_rows):
            # Always resolve DWG inside the audited case directory first (never follow stale external paths)
            dwg_path = s5c_dir / row.get("name", "")
            if not dwg_path.is_file():
                cand_ext = Path(row.get("compose", {}).get("out_dwg", ""))
                if cand_ext.is_file() and str(cand_ext.resolve()).startswith(str(case)):
                    dwg_path = cand_ext
            tpl_name = row.get("verify", {}).get("template", "")
            if not dwg_path.is_file():
                rec.check(d7, f"D7_dwg_exists_{idx_r}", False, message=f"Missing DWG {dwg_path}")
                continue
            doc = None
            if not skip_dwg_rerun:
                doc, err = _dxfout_from_dwg(dwg_path, Path(td) / f"dwg_{idx_r}")
                rec.check(d7, f"D7_autocad_readback_{idx_r}", doc is not None, message=f"AutoCAD readback failed: {err}")
            if doc is None:
                continue
            dxf_docs[tpl_name] = (doc, row)
            aud = doc.audit()
            rec.check(d7, f"D7_ezdxf_audit_{tpl_name}", len(aud.errors) == 0,
                      message=f"{tpl_name} DXF audit errors={len(aud.errors)}")
            msp = doc.modelspace()
            tpl = next((t for t in tpl_spec["templates"] if t["filename"] == tpl_name), None)
            if tpl:
                allowed_layers = {l["name"] for l in tpl["layers"]}
                allowed_styles = {s["name"] for s in tpl["text_styles"]}
                allowed_dims = {d["name"] for d in tpl["dim_styles"]}
                bad_l = [e.dxftype() for e in msp if e.dxf.layer not in allowed_layers]
                bad_s = [e.dxf.style for e in msp.query("TEXT MTEXT") if e.dxf.style not in allowed_styles]
                bad_d = [e.dxf.dimstyle for e in msp.query("DIMENSION") if e.dxf.dimstyle not in allowed_dims]
                rec.check(d7, f"D7_layers_styles_{tpl_name}", not bad_l and not bad_s and not bad_d,
                          message=f"{tpl_name} illegal layers/styles/dimstyles", evidence={"layers": bad_l[:5], "styles": bad_s[:5], "dims": bad_d[:5]})

            hatches = [e for e in msp.query("HATCH") if e.dxf.layer == "剖面符号"]
            rec.check(d7, f"D7_section_hatch_{tpl_name}", len(hatches) >= 1, message=f"{tpl_name} missing section hatch")

            dims = list(msp.query("DIMENSION"))
            min_dims = 15 if tpl_name == "A3_新.dwt" else 4
            rec.check(d7, f"D7_dim_count_{tpl_name}", len(dims) >= min_dims,
                      message=f"{tpl_name} insufficient dimensions: {len(dims)} < {min_dims}",
                      evidence={"dim_count": len(dims), "min_required": min_dims})

            # Check fit tolerance tokens in DIMENSION text & TEXT entities
            all_texts = [str(d.dxf.get("text", "")) for d in dims] + [str(t.dxf.text) for t in msp.query("TEXT")]
            joined_txt = " ".join(all_texts)
            bad_fits = re.findall(r"\b(?:H1[0-9]|E1[0-9]|F1[0-9]|d1[1-9]|c1[1-9])\b", joined_txt)
            rec.check(d7, f"D7_no_corrupted_fit_{tpl_name}", len(bad_fits) == 0,
                      message=f"{tpl_name} contains invalid/corrupted fit tolerance {bad_fits}", evidence=bad_fits)
            if tpl_name == "A3_新.dwt":
                rec.check(d7, "D7_shaft_fit_tokens", ("k6" in joined_txt) and ("N9" in joined_txt),
                          message="Shaft drawing missing mandatory k6 / N9 fit tolerances")
            elif tpl_name == "A2_新.dwt":
                rec.check(d7, "D7_gear_fit_tokens", ("H7" in joined_txt) and ("JS9" in joined_txt),
                          message="Gear drawing missing mandatory H7 / JS9 fit tolerances")

            # Scale & title block check
            tb = [e for e in msp.query("INSERT") if e.dxf.name == "标题栏填写"]
            rec.check(d7, f"D7_titleblock_{tpl_name}", len(tb) >= 1, message=f"{tpl_name} missing titleblock")
            if tb:
                atts = {a.dxf.tag: a.dxf.text.strip() for a in tb[0].attribs}
                rec.check(d7, f"D7_scale_valid_{tpl_name}", atts.get("比例") in {"1:1", "1:1.5", "1:2", "1:2.5", "1:5", "2:1"},
                          message=f"{tpl_name} non-standard scale {atts.get('比例')}")

    # D8: Drawing-to-3D & BOM cross-check
    if "A1_新.dwt" in dxf_docs:
        doc_a1, _ = dxf_docs["A1_新.dwt"]
        msp_a1 = doc_a1.modelspace()
        bom_inserts = [e for e in msp_a1.query("INSERT") if e.dxf.name == "明细表"]
        dwg_bom_rows = [{a.dxf.tag: a.dxf.text.strip() for a in ins.attribs} for ins in bom_inserts]
        dwg_codes = {r.get("代号", "") for r in dwg_bom_rows}
        # Verify all 3 bearings, motor, and output coupling appear accurately in DWG BOM
        for sk in ("shaft_I", "shaft_II", "shaft_III"):
            b_des = str(m14.get("selected", {}).get(sk, {}).get("designation", ""))
            bom_match = any(
                isinstance(it.get("spec"), dict) and it["spec"].get("designation") == b_des
                for it in bom if it.get("item") == f"{sk}_bearing"
            )
            rec.check(d8, f"D8_bom_json_bearing_{sk}", bom_match,
                      message=f"bom.json {sk}_bearing does not match M14 {b_des}")
            rec.check(d8, f"D8_dwg_bom_bearing_{sk}", b_des in dwg_codes,
                      message=f"Assembly DWG BOM missing or mismatched bearing {b_des}",
                      evidence={"expected": b_des, "dwg_codes": sorted(c for c in dwg_codes if c.isdigit())})

        mot_model = str(m01.get("motor", {}).get("model", ""))
        rec.check(d8, "D8_dwg_bom_motor", mot_model in dwg_codes,
                  message=f"Assembly DWG BOM missing motor {mot_model}")

    if "A3_新.dwt" in dxf_docs:
        _, row_a3 = dxf_docs["A3_新.dwt"]
        sh1_len = float(cad.get("shafts", {}).get("shaft_I", {}).get("total_length_mm", 0.0))
        v_main = row_a3.get("compose", {}).get("view_bboxes", {}).get("main", {})
        sc_a3 = float(row_a3.get("compose", {}).get("scale", 1.0))
        ext_2d = float(v_main.get("width", 0.0)) / max(1e-6, sc_a3)
        rec.check(d8, "D8_shaft_2d_3d_extent", abs(ext_2d - sh1_len) <= 1.5,
                  message=f"Shaft 2D extent {ext_2d:.2f} != 3D {sh1_len:.2f} mm", evidence={"2d": ext_2d, "3d": sh1_len})

    if "A2_新.dwt" in dxf_docs:
        _, row_a2 = dxf_docs["A2_新.dwt"]
        g4_da = float(gears_cad.get("gear_4", {}).get("da", 0.0))
        v_main = row_a2.get("compose", {}).get("view_bboxes", {}).get("main", {})
        sc_a2 = float(row_a2.get("compose", {}).get("scale", 1.0))
        ext_2d = float(v_main.get("width", 0.0)) / max(1e-6, sc_a2)
        rec.check(d8, "D8_gear_2d_3d_extent", abs(ext_2d - g4_da) <= 1.5,
                  message=f"Gear 2D extent {ext_2d:.2f} != 3D da {g4_da:.2f} mm", evidence={"2d": ext_2d, "3d": g4_da})

    # =========================================================================
    # D9: report_consistency (8 pts)
    # =========================================================================
    d9 = "D9_report_consistency"
    vb_m03 = m03.get("vbelt")
    has_vbelt = isinstance(vb_m03, dict) or any(
        inputs.get("front_drive") == "vbelt" for inputs in (raw_inputs, eng_inputs)
    )
    ka_v = vb_m03.get("K_A", vb_m03.get("KA")) if isinstance(vb_m03, dict) else None
    rep_dir = case / "reports"
    docx_files = list(rep_dir.glob("*_report.docx")) if rep_dir.is_dir() else []
    pdf_files = list(rep_dir.glob("*_report.pdf")) if rep_dir.is_dir() else []
    rec.check(d9, "D9_report_files_exist", bool(docx_files and pdf_files), message="Missing DOCX or PDF report")

    if docx_files and pdf_files:
        doc_rep = Document(docx_files[0])
        rec.check(d9, "D9_docx_tables_count", len(doc_rep.tables) >= 10,
                  message=f"DOCX table count {len(doc_rep.tables)} < 10")
        docx_text = "\n".join(p.text for p in doc_rep.paragraphs) + "\n" + "\n".join(
            c.text.strip() for t in doc_rep.tables for r in t.rows for c in r.cells
        )
        with fitz.open(pdf_files[0]) as pdf_doc:
            rec.check(d9, "D9_pdf_pages_count", len(pdf_doc) >= 10, message=f"PDF page count {len(pdf_doc)} < 10")
            pdf_text = "\n".join(page.get_text() for page in pdf_doc)
            if has_vbelt:
                pdf_ka = _pdf_ka_values(pdf_doc)

        # Verify exact tokens in BOTH DOCX and PDF
        a1_str = f"{float(s1.get('a_mm', 0.0)):.2f}"
        a2_str = f"{float(s2.get('a_mm', 0.0)):.2f}"
        expected_tokens = {
            "motor": str(m01.get("motor", {}).get("model", "")),
            "a1": a1_str,
            "a2": a2_str,
            "brg_I": str(m14.get("selected", {}).get("shaft_I", {}).get("designation", "")),
            "brg_II": str(m14.get("selected", {}).get("shaft_II", {}).get("designation", "")),
            "brg_III": str(m14.get("selected", {}).get("shaft_III", {}).get("designation", "")),
        }
        for tk_name, tk_val in expected_tokens.items():
            rec.check(d9, f"D9_docx_token_{tk_name}", tk_val in docx_text,
                      message=f"DOCX missing/mismatched {tk_name}={tk_val}")
            rec.check(d9, f"D9_pdf_token_{tk_name}", tk_val in pdf_text,
                      message=f"PDF missing/mismatched {tk_name}={tk_val}")

        if gate.get("qualified") is True:
            has_draft = any(re.search(r"COURSE\s+DRAFT|UNVERIFIED|课程设计草稿|待核验", text, re.I)
                            for text in (docx_text, pdf_text))
            rec.check(d9, "D9_no_unverified_draft_banner", not has_draft,
                      message="Qualified report contains COURSE DRAFT / UNVERIFIED / 课程设计草稿 / 待核验")

        if has_vbelt:
            docx_ka = _docx_ka_values(doc_rep)
            input_ka = {source: inputs["vbelt_KA"] for source, inputs in
                        (("input.json", raw_inputs), ("engineering.json", eng_inputs)) if "vbelt_KA" in inputs}
            ka_ok = (bool(docx_ka and pdf_ka)
                     and all(_ka_matches(value, ka_v) for value in [*docx_ka, *pdf_ka, *input_ka.values()]))
            rec.check(d9, "D9_vbelt_ka_in_report", ka_ok,
                      message=f"V-belt KA missing or inconsistent with M03 KA={ka_v}",
                      evidence={"docx": docx_ka, "pdf": pdf_ka, "inputs": input_ka, "M03": ka_v})

        # Verify DOCX conclusion & geometry tables don't contain conflicting stale center distances or bearings
        for tbl in doc_rep.tables:
            for row in tbl.rows:
                cells = [c.text.strip() for c in row.cells]
                if cells and cells[0].startswith("中心距 a"):
                    rec.check(d9, "D9_docx_table_center_dist",
                              (a1_str in cells[1] or str(int(round(float(s1["a_mm"])))) in cells[1])
                              and (a2_str in cells[2] or str(int(round(float(s2["a_mm"])))) in cells[2]),
                              message="DOCX center distance table disagrees with M08",
                              evidence={"row": cells, "expected": [a1_str, a2_str]})
                if cells and cells[0] == "I 轴" and len(cells) >= 2 and any(b in cells[1] for b in ("302", "303", "62", "63")):
                    b_exp = expected_tokens["brg_I"]
                    rec.check(d9, "D9_docx_table_bearing_I", b_exp in cells[1],
                              message="DOCX bearing table disagrees with M14", evidence={"row": cells, "expected": b_exp})

    # =========================================================================
    # D10: deliverables_integrity (8 pts)
    # =========================================================================
    d10 = "D10_deliverables_integrity"
    rec.check(d10, "D10_gate_qualified",
              gate.get("qualified") is True and gate.get("pending") == [] and gate.get("failed") == [],
              message="gate.json not QUALIFIED or has pending/failed items",
              evidence={"qualified": gate.get("qualified"), "pending": gate.get("pending"), "failed": gate.get("failed")})

    file_hashes = gate.get("files", {})
    rec.check(d10, "D10_manifest_nonempty", len(file_hashes) >= 50, message="gate.json files manifest incomplete")
    hash_mismatches: list[str] = []
    for rel, exp_sha in file_hashes.items():
        fp = case / rel
        if not fp.is_file() or _sha256(fp) != exp_sha:
            hash_mismatches.append(rel)
    rec.check(d10, "D10_sha256_integrity", len(hash_mismatches) == 0,
              message=f"File SHA-256 mismatch count={len(hash_mismatches)}", evidence=hash_mismatches[:10])

    tr_p = case / "source_traceability.json"
    if rec.check(d10, "D10_traceability_file_exists", tr_p.is_file(), severity="critical",
                 message="Missing source_traceability.json"):
        try:
            tr_doc = _read_json(tr_p)
        except (ValueError, OSError) as exc:
            tr_doc = {"_parse_error": str(exc)}
        if not isinstance(tr_doc, dict):
            tr_doc = {}
        entries = tr_doc.get("entries")
        if not isinstance(entries, list):
            entries = []
        bad_tr = []
        vb_seen = False
        for entry in entries:
            if not isinstance(entry, dict):
                bad_tr.append("invalid entry")
                continue
            key, value = entry.get("key"), str(entry.get("value"))
            valid = entry.get("verified") is True and "None" not in value
            if key == "vbelt_drive":
                vb_seen = True
                values = re.findall(r"\bKA\s*=\s*([^\s,，;；]*)", value)
                valid = valid and len(values) == 1 and _ka_matches(values[0], ka_v, exact=True)
            if not valid:
                bad_tr.append(key)
        if has_vbelt and not vb_seen:
            bad_tr.append("vbelt_drive")
        rec.check(d10, "D10_traceability_verified_no_none",
                  tr_doc.get("all_sources_verified") is True and bool(entries) and not bad_tr,
                  message=f"Traceability incomplete, contains None or disagrees with M03: {bad_tr}",
                  evidence={"all_sources_verified": tr_doc.get("all_sources_verified"), "bad_entries": bad_tr,
                            "M03_KA": ka_v, "parse_error": tr_doc.get("_parse_error")})

    # =========================================================================
    # Deterministic 100-Point Scoring + Hard Zero-Tolerance Veto
    # =========================================================================
    domain_scores: dict[str, dict[str, Any]] = {}
    raw_total = 0.0
    for dom, weight in DOMAIN_WEIGHTS.items():
        checks = rec.domain_checks[dom]
        ratio = (sum(1 for c in checks if c) / len(checks)) if checks else 0.0
        pts = round(weight * ratio, 2)
        raw_total += pts
        domain_scores[dom] = {
            "weight": weight,
            "checks_total": len(checks),
            "checks_passed": sum(1 for c in checks if c),
            "score": pts,
        }

    critical_cnt = sum(1 for f in rec.findings if f["severity"] == "critical")
    major_cnt = sum(1 for f in rec.findings if f["severity"] == "major")
    raw_total = round(raw_total, 2)
    final_score = min(raw_total, 59.0) if critical_cnt > 0 else raw_total
    passed = (critical_cnt == 0) and (final_score >= 95.0)
    verdict = "PASS" if passed else "FAIL"

    return {
        "auditor": "mechanical-design-auditor",
        "version": "1.0.1",
        "case_dir": str(case),
        "verdict": verdict,
        "passed": passed,
        "total_score": final_score,
        "raw_score": raw_total,
        "critical_error_count": critical_cnt,
        "major_error_count": major_cnt,
        "domain_scores": domain_scores,
        "findings": rec.findings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Independent 10-Domain Mechanical Design Auditor")
    ap.add_argument("--case-dir", required=True, type=Path)
    ap.add_argument("--task-file", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--skip-nx-rerun", action="store_true")
    ap.add_argument("--skip-dwg-rerun", action="store_true")
    args = ap.parse_args()

    res = run_audit(
        args.case_dir,
        task_file=args.task_file,
        skip_nx_rerun=args.skip_nx_rerun,
        skip_dwg_rerun=args.skip_dwg_rerun,
    )
    out_path = args.out or (args.case_dir / "independent_audit_report.json")
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"AUDITOR_VERDICT={res['verdict']} SCORE={res['total_score']}/100 "
        f"CRITICAL={res['critical_error_count']} MAJOR={res['major_error_count']} -> {out_path}"
    )
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
