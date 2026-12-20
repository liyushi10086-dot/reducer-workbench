"""Stage 12B Fault-Injection Test Suite (Clean Baseline + 10 Fault Scenarios).

STRICT INDEPENDENCE: ZERO imports from plugins.gearbox, core.*, or skills/mechanical-design/scripts.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import ezdxf
from docx import Document

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from auditor import ACCORE_EXE, _build_nx_env, _find_nx_run_journal, run_audit

REPO_ROOT = SCRIPT_DIR.parents[2]
BASELINE_CASE = REPO_ROOT / "generated" / "v08_stage12a_tcexam95" / "tc_exam_95"
OUT_REPORT = REPO_ROOT / "training" / "ACCEPTANCE_REPORTS" / "stage12b_fault_injection_results.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resync_gate_hashes(case: Path) -> None:
    gate_p = case / "gate.json"
    gate = json.loads(gate_p.read_text(encoding="utf-8"))
    manifest = {
        p.relative_to(case).as_posix(): _sha256(p)
        for p in sorted(case.rglob("*"))
        if p.is_file() and p != gate_p and p.name != "independent_audit_report.json"
    }
    gate["files"] = manifest
    gate_p.write_text(json.dumps(gate, ensure_ascii=False, indent=2), encoding="utf-8")


def _dwg_to_dxf(dwg_path: Path, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    in_dwg = work_dir / "edit_in.dwg"
    out_dxf = work_dir / "edit_in.dxf"
    scr = work_dir / "to_dxf.scr"
    if out_dxf.exists():
        out_dxf.unlink()
    shutil.copy2(dwg_path, in_dwg)
    scr.write_text(f'_.DXFOUT\n"{out_dxf}"\n16\n_.QUIT\n_Y\n', encoding="ascii")
    proc = subprocess.run(
        [str(ACCORE_EXE), "/i", str(in_dwg), "/s", str(scr), "/l", "en-US"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0 or not out_dxf.exists():
        raise RuntimeError(f"DXFOUT failed for {dwg_path}")
    return out_dxf


def _dxf_to_dwg(dxf_path: Path, dwg_out: Path, work_dir: Path) -> None:
    in_dxf = work_dir / "edit_out.dxf"
    out_dwg = work_dir / "edit_out.dwg"
    scr = work_dir / "to_dwg.scr"
    if out_dwg.exists():
        out_dwg.unlink()
    if Path(dxf_path).resolve() != in_dxf.resolve():
        shutil.copy2(dxf_path, in_dxf)
    scr.write_text(f'_.SAVEAS\n2018\n"{out_dwg}"\n_.QUIT\n_Y\n', encoding="ascii")
    proc = subprocess.run(
        [str(ACCORE_EXE), "/i", str(in_dxf), "/s", str(scr), "/l", "en-US"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0 or not out_dwg.exists():
        raise RuntimeError(f"SAVEAS DWG failed for {dwg_out}")
    shutil.copy2(out_dwg, dwg_out)


def _inject_nx_gear_interference(cad_dir: Path) -> None:
    """Run strict Python 3.6.5 NXOpen journal to move gear_z2 into high_speed_shaft."""
    nx_exe = _find_nx_run_journal()
    if nx_exe is None:
        raise RuntimeError("NX 12 run_journal.exe not found")
    journal_code = '''# NX 12 Python 3.6.5
import os
import NXOpen
import NXOpen.Positioning

folder = os.environ["AUTOLAB_FI_CAD"]
s = NXOpen.Session.GetSession()
s.Parts.LoadOptions.UsePartialLoading = False
part, st = s.Parts.OpenBaseDisplay(os.path.join(folder, "gearbox_assembly.prt"))
st.Dispose()
pos = part.ComponentAssembly.Positioner
for c in list(pos.Constraints):
    if "gear_z2" in c.Name:
        c.Suppressed = True
comp = next(c for c in part.ComponentAssembly.RootComponent.GetChildren() if "gear_z2" in c.DisplayName.lower() or "gear_z2" in c.Prototype.FullPath.lower())
part.ComponentAssembly.MoveComponent(comp, NXOpen.Vector3d(-25.0, 0.0, 0.0), NXOpen.Matrix3x3())
part.Save(NXOpen.BasePart.SaveComponents.TrueValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
s.Parts.CloseAll(NXOpen.BasePart.CloseModified.CloseModified, None)
'''
    jpath = cad_dir / "_fi_shift_gear.py"
    jpath.write_text(journal_code, encoding="utf-8")
    env = _build_nx_env()
    env["AUTOLAB_FI_CAD"] = str(cad_dir)
    proc = subprocess.run(
        [str(nx_exe), str(jpath)],
        cwd=cad_dir, env=env, capture_output=True, text=True, timeout=180,
    )
    jpath.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError(f"NX interference injection failed: {proc.stdout}\n{proc.stderr}")


def run_all_scenarios() -> dict[str, Any]:
    if not BASELINE_CASE.is_dir():
        raise FileNotFoundError(f"Baseline case missing: {BASELINE_CASE}")

    scenarios: list[dict[str, Any]] = []

    def _run_one(
        sid: str,
        desc: str,
        expected_domains: set[str],
        expect_pass: bool,
        mutator,
        *,
        skip_nx: bool = True,
        skip_dwg: bool = True,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix=f"fi_{sid}_") as td:
            case = Path(td) / "tc_exam_95"
            shutil.copytree(BASELINE_CASE, case)
            mutator(case, Path(td))
            res = run_audit(case, skip_nx_rerun=skip_nx, skip_dwg_rerun=skip_dwg)
            crit_domains = {f["domain"] for f in res["findings"] if f["severity"] == "critical"}
            if expect_pass:
                ok = res["passed"] and res["critical_error_count"] == 0 and res["total_score"] >= 97.0
            else:
                ok = (not res["passed"]) and (res["critical_error_count"] >= 1) and bool(crit_domains & expected_domains)
            scenarios.append({
                "scenario_id": sid,
                "description": desc,
                "expect_pass": expect_pass,
                "expected_domains": sorted(expected_domains),
                "auditor_verdict": res["verdict"],
                "total_score": res["total_score"],
                "critical_error_count": res["critical_error_count"],
                "triggered_critical_domains": sorted(crit_domains),
                "scenario_passed": ok,
                "sample_findings": res["findings"][:5],
            })
            print(f"[{sid}] verdict={res['verdict']} score={res['total_score']} crit={res['critical_error_count']} domains={sorted(crit_domains)} -> {'OK' if ok else 'MISS'}")

    # 0. Clean baseline with FULL live NX + AutoCAD readback
    _run_one(
        "FI-00_clean_baseline",
        "Clean Stage 12A baseline with full NX 12 + AutoCAD 2018 live readback",
        set(),
        True,
        lambda c, t: None,
        skip_nx=False,
        skip_dwg=False,
    )

    # 1. Wrong shaft diameter
    def _fi01(case: Path, td: Path) -> None:
        eng_p = case / "engineering.json"
        eng = json.loads(eng_p.read_text(encoding="utf-8"))
        eng["modules"]["M11_shaft_design"]["summary"]["shaft_I"]["d_bearing_mm"] = 14.0
        eng_p.write_text(json.dumps(eng, ensure_ascii=False, indent=2), encoding="utf-8")
        cad_p = case / "cad" / "gearbox_cad_spec.json"
        cad = json.loads(cad_p.read_text(encoding="utf-8"))
        for b in cad["bearings"]["shaft_I"]:
            b["d"] = 14.0
        cad_p.write_text(json.dumps(cad, ensure_ascii=False, indent=2), encoding="utf-8")
        _resync_gate_hashes(case)

    _run_one("FI-01_wrong_shaft_diameter", "Undersized 14mm shaft I bearing journal", {"D3_strength_fatigue_life"}, False, _fi01)

    # 2. Wrong gear helix hand
    def _fi02(case: Path, td: Path) -> None:
        cad_p = case / "cad" / "gearbox_cad_spec.json"
        cad = json.loads(cad_p.read_text(encoding="utf-8"))
        cad["gears"]["gear_3"]["helix_hand"] = "RH"
        cad["gears"]["gear_3"]["beta_deg"] = abs(cad["gears"]["gear_3"]["beta_deg"])
        cad_p.write_text(json.dumps(cad, ensure_ascii=False, indent=2), encoding="utf-8")
        _resync_gate_hashes(case)

    _run_one("FI-02_wrong_gear_helix_hand", "gear_3 flipped to RH opposing gear_2 LH", {"D4_gear_hand_forces"}, False, _fi02)

    # 3. Insufficient bearing life
    def _fi03(case: Path, td: Path) -> None:
        eng_p = case / "engineering.json"
        eng = json.loads(eng_p.read_text(encoding="utf-8"))
        eng["inputs"]["service_life_h"] = 500000.0
        eng_p.write_text(json.dumps(eng, ensure_ascii=False, indent=2), encoding="utf-8")
        inp_p = case / "input.json"
        inp = json.loads(inp_p.read_text(encoding="utf-8"))
        inp["inputs"]["service_life_h"] = 500000.0
        inp_p.write_text(json.dumps(inp, ensure_ascii=False, indent=2), encoding="utf-8")
        _resync_gate_hashes(case)

    _run_one("FI-03_insufficient_bearing_life", "Service life 500000h exceeds bearing L10h", {"D3_strength_fatigue_life"}, False, _fi03)

    # 4. Real NX assembly interference (LIVE NX 12 readback!)
    def _fi04(case: Path, td: Path) -> None:
        _inject_nx_gear_interference(case / "cad")
        _resync_gate_hashes(case)

    _run_one("FI-04_assembly_interference", "Live NX 12 gear_z2 shifted -25mm into shaft_I", {"D5_nx_readback_constraints"}, False, _fi04, skip_nx=False)

    # 5. Missing drawing dimensions (LIVE AutoCAD 2018 readback!)
    def _fi05(case: Path, td: Path) -> None:
        dwg = case / "drawings_5c" / "tc_exam_95_输入轴_5C.dwg"
        w = td / "fi05_dwg"
        dxf_p = _dwg_to_dxf(dwg, w)
        doc = ezdxf.readfile(str(dxf_p))
        msp = doc.modelspace()
        for dim in list(msp.query("DIMENSION")):
            msp.delete_entity(dim)
        doc.saveas(str(dxf_p))
        _dxf_to_dwg(dxf_p, dwg, w)
        _resync_gate_hashes(case)

    _run_one("FI-05_missing_drawing_dimension", "All DIMENSION entities stripped from shaft DWG", {"D7_cad_drawing_standards"}, False, _fi05, skip_dwg=False)

    # 6. Wrong drawing tolerance & fit clearance (LIVE AutoCAD 2018 readback!)
    def _fi06(case: Path, td: Path) -> None:
        dwg = case / "drawings_5c" / "tc_exam_95_低速大齿轮_5C.dwg"
        w = td / "fi06_dwg"
        dxf_p = _dwg_to_dxf(dwg, w)
        doc = ezdxf.readfile(str(dxf_p))
        msp = doc.modelspace()
        for dim in msp.query("DIMENSION"):
            t = str(dim.dxf.get("text", ""))
            if "H7" in t:
                dim.dxf.text = t.replace("H7", "H11")
        doc.saveas(str(dxf_p))
        _dxf_to_dwg(dxf_p, dwg, w)
        tol_p = case / "tolerance_and_reliability.json"
        tol = json.loads(tol_p.read_text(encoding="utf-8"))
        tol["fits"]["items"][0]["min_clearance_um"] = 50
        tol_p.write_text(json.dumps(tol, ensure_ascii=False, indent=2), encoding="utf-8")
        _resync_gate_hashes(case)

    _run_one("FI-06_wrong_drawing_tolerance", "Corrupted H7->H11 in gear DWG & clearance on P0/k6 fit", {"D6_motion_tolerance_disassembly", "D7_cad_drawing_standards"}, False, _fi06, skip_dwg=False)

    # 7. BOM mismatch (bom.json + assembly DWG BOM)
    def _fi07(case: Path, td: Path) -> None:
        bom_p = case / "bom.json"
        bom = json.loads(bom_p.read_text(encoding="utf-8"))
        for row in bom:
            if row.get("item") == "shaft_I_bearing":
                row["spec"]["designation"] = "30209"
        bom_p.write_text(json.dumps(bom, ensure_ascii=False, indent=2), encoding="utf-8")
        dwg = case / "drawings_5c" / "tc_exam_95_二级减速器装配图_5C.dwg"
        w = td / "fi07_dwg"
        dxf_p = _dwg_to_dxf(dwg, w)
        doc = ezdxf.readfile(str(dxf_p))
        for ins in doc.modelspace().query("INSERT"):
            if ins.dxf.name == "明细表":
                for att in ins.attribs:
                    if att.dxf.tag == "代号" and att.dxf.text.strip() == "30206":
                        att.dxf.text = "30209"
        doc.saveas(str(dxf_p))
        _dxf_to_dwg(dxf_p, dwg, w)
        _resync_gate_hashes(case)

    _run_one("FI-07_bom_mismatch", "Bearing designation altered to 30209 in bom.json & assembly DWG", {"D8_drawing_3d_bom_consistency"}, False, _fi07, skip_dwg=False)

    # 8. Stale report data
    def _fi08(case: Path, td: Path) -> None:
        docx_p = case / "reports" / "tc_exam_95_report.docx"
        doc = Document(docx_p)
        for tbl in doc.tables:
            for row in tbl.rows:
                if row.cells and row.cells[0].text.strip().startswith("中心距 a"):
                    row.cells[1].text = "999.99"
        doc.save(docx_p)
        _resync_gate_hashes(case)

    _run_one("FI-08_stale_report_data", "Stale center distance 999.99 in DOCX report table", {"D9_report_consistency"}, False, _fi08)

    # 9. Tampered file hash
    def _fi09(case: Path, td: Path) -> None:
        eng_p = case / "engineering.json"
        eng_p.write_text(eng_p.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    _run_one("FI-09_tampered_file_hash", "engineering.json modified without updating gate.json SHA-256", {"D10_deliverables_integrity"}, False, _fi09)

    # 10. 3D STEP helix mismatch
    def _fi10(case: Path, td: Path) -> None:
        shutil.copy2(case / "step_gears" / "gear_z1.stp", case / "step_gears" / "gear_z3.stp")
        _resync_gate_hashes(case)

    _run_one("FI-10_3d_step_helix_mismatch", "gear_z3.stp replaced with RH gear_z1.stp while spec expects LH", {"D4_gear_hand_forces"}, False, _fi10)

    fault_rows = [s for s in scenarios if not s["expect_pass"]]
    detected = sum(1 for s in fault_rows if s["scenario_passed"])
    summary = {
        "total_scenarios": len(scenarios),
        "clean_baseline_passed": scenarios[0]["scenario_passed"],
        "clean_baseline_score": scenarios[0]["total_score"],
        "fault_scenarios_total": len(fault_rows),
        "fault_scenarios_detected": detected,
        "critical_detection_rate_pct": round(100.0 * detected / len(fault_rows), 2),
        "all_passed": all(s["scenario_passed"] for s in scenarios),
        "scenarios": scenarios,
    }
    OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    OUT_REPORT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nFAULT_INJECTION_SUMMARY: baseline={summary['clean_baseline_score']}/100, detected={detected}/{len(fault_rows)} ({summary['critical_detection_rate_pct']}%)")
    return summary


if __name__ == "__main__":
    rep = run_all_scenarios()
    raise SystemExit(0 if rep["all_passed"] else 1)
