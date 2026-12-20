"""Stage 12C: Autonomous design -> independent audit -> diagnosis -> repair -> re-audit loop."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parents[2]
AUDITOR_SCRIPT = REPO_ROOT / "skills" / "mechanical-design-auditor" / "scripts" / "auditor.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from run import VERSION, worker

_PARAM_TO_FIRST_MODULE: dict[str, str] = {
    "belt_force_N": "M01_motor_selection",
    "belt_speed_ms": "M01_motor_selection",
    "drum_diameter_mm": "M01_motor_selection",
    "front_drive": "M01_motor_selection",
    "i_vbelt": "M03_ratio_allocation",
    "vbelt_KA": "M03_ratio_allocation",
    "i1_override": "M03_ratio_allocation",
    "service_life_h": "M07_gear_material",
    "pinion_material": "M07_gear_material",
    "gear_material": "M07_gear_material",
    "gear_type": "M08_gear_geometry",
    "helix_angle_deg": "M08_gear_geometry",
    "face_width_coeff_psi_d": "M08_gear_geometry",
    "backlash_mm": "M08_gear_geometry",
    "shaft_material": "M11_shaft_design",
    "min_bearing_bores": "M11_shaft_design",
}

_ALL_MODULES: list[str] = [
    "M01_motor_selection", "M02_total_ratio", "M03_ratio_allocation",
    "M04_shaft_powers", "M05_shaft_speeds", "M06_shaft_torques",
    "M07_gear_material", "M08_gear_geometry", "M09_contact_fatigue",
    "M10_bending_fatigue", "M11_shaft_design", "M12_shaft_loads_plots",
    "M13_shaft_strength", "M14_bearing_selection", "M15_bearing_life",
    "M16_flat_keys", "M17_coupling_selection", "M18_housing_design",
    "M19_lubrication_sealing",
]


def compute_impact_propagation(old_inputs: dict[str, Any], new_inputs: dict[str, Any]) -> dict[str, Any]:
    """Identify all affected modules, CAD parts, drawings, and reports when design inputs change."""
    all_keys = sorted(set(old_inputs.keys()) | set(new_inputs.keys()))
    changed = [k for k in all_keys if old_inputs.get(k) != new_inputs.get(k)]
    if not changed:
        return {
            "changed_keys": [],
            "affected_modules": [],
            "affected_cad_parts": [],
            "affected_drawings": [],
            "affected_reports": [],
            "full_rebuild_required": False,
        }

    earliest_idx = len(_ALL_MODULES)
    for k in changed:
        first_mod = _PARAM_TO_FIRST_MODULE.get(k, "M01_motor_selection")
        if first_mod in _ALL_MODULES:
            earliest_idx = min(earliest_idx, _ALL_MODULES.index(first_mod))

    affected_modules = _ALL_MODULES[earliest_idx:]
    affected_parts = [
        "high_speed_shaft.prt", "intermediate_shaft.prt", "low_speed_shaft.prt",
        "bearing_s1.prt", "bearing_s2.prt", "bearing_s3.prt",
        "housing_base.prt", "housing_cover.prt", "end_caps.prt", "gearbox_assembly.prt",
    ]
    if earliest_idx <= _ALL_MODULES.index("M08_gear_geometry"):
        affected_parts = ["gear_z1.stp", "gear_z2.prt", "gear_z3.prt", "gear_z4.prt"] + affected_parts

    return {
        "changed_keys": changed,
        "changes": {k: {"old": old_inputs.get(k), "new": new_inputs.get(k)} for k in changed},
        "affected_modules": affected_modules,
        "affected_cad_parts": affected_parts,
        "affected_drawings": [
            "*_输入轴_5C.dwg", "*_低速大齿轮_5C.dwg", "*_二级减速器装配图_5C.dwg",
        ],
        "affected_reports": [
            "*_report.docx", "*_report.pdf", "*_summary.xlsx", "bom.json", "consistency_report.json",
        ],
        "full_rebuild_required": True,
    }


def _bump_shaft_bores(repaired: dict[str, Any], shafts: list[str], step_mm: int = 5) -> tuple[dict[str, Any], str]:
    inp = repaired.setdefault("inputs", {})
    mb = dict(inp.get("min_bearing_bores") or {})
    bumped_list = []
    for sk in shafts:
        cur = int(mb.get(sk, 25))
        nxt = min(80, cur + step_mm)
        if nxt > cur:
            mb[sk] = nxt
            bumped_list.append(f"{sk}->{nxt}mm")
    if not bumped_list:
        return repaired, ""
    inp["min_bearing_bores"] = mb
    return repaired, f"bump_bearing_bores:{','.join(bumped_list)}"


def classify_and_plan_repair(
    gate: dict[str, Any],
    audit_report: dict[str, Any] | None,
    work_job: dict[str, Any],
    round_idx: int,
    *,
    user_locked_i1: bool = False,
) -> tuple[str, dict[str, Any] | None, str | None]:
    """Classify failure deterministically and propose a bounded, physics-sound repair."""
    repaired = json.loads(json.dumps(work_job))
    err_text = str(gate.get("error") or "")
    failed = list(gate.get("failed") or [])
    findings = (audit_report or {}).get("findings") or []
    finding_ids = " ".join(str(f.get("check_id", "")) + " " + str(f.get("message", "")) for f in findings)
    combined = " ".join(failed) + " " + err_text + " " + finding_ids

    # 1. Unrecoverable engineering constraints -> STOP immediately
    if "M07_gear_material" in combined or "delta_HBW" in combined or "limit_motor_kW" in combined:
        return "UNRECOVERABLE_INPUT_OR_LIMIT", None, "unrecoverable_engineering_constraint"
    if gate.get("state") == "BLOCKED" and (
        "unsupported" in err_text.lower() or "expected finite positive" in err_text.lower() or "outside catalog" in err_text.lower()
    ):
        return "UNRECOVERABLE_INPUT_OR_LIMIT", None, "invalid_input_specification"

    # 2. Speed error or ratio allocation out of bounds
    if "limit_speed_error_pct" in combined or "D1_speed_error_limit" in combined or "M03_ratio_allocation" in combined:
        inp = repaired.setdefault("inputs", {})
        if not user_locked_i1 and "i1_override" in inp:
            inp.pop("i1_override", None)
        repaired["ratios"] = [2.8, 3.0, 3.2, 3.5, 3.8, 4.0, 4.2, 4.5, 4.8, 5.0, 5.4]
        if inp.get("front_drive") == "vbelt" and round_idx >= 2:
            cur_iv = float(inp.get("i_vbelt", 2.0))
            inp["i_vbelt"] = round(min(3.5, max(1.7, cur_iv + (0.15 if round_idx % 2 == 0 else -0.15))), 2)
        return "SPEED_ERROR", repaired, "expand_ratio_grid_and_vbelt_tune"

    interference = (combined + " " + str(gate.get("pending") or [])).lower()
    if any(token in interference for token in (
        "assembly_interference", "d5_nx_zero_interference",
        "gear2_shaft3_radial_interference", "overlap",
    )):
        if not user_locked_i1:
            repaired.setdefault("inputs", {}).pop("i1_override", None)
            repaired["ratios"] = [2.0, 2.2, 2.4, 2.6, 2.8, 3.0, 3.2, 3.5, 3.8, 4.0, 4.2, 4.5]
        return "ASSEMBLY_INTERFERENCE", repaired, "expand_ratio_grid_for_radial_clearance"

    # 3. Shaft stiffness, fatigue, key, or bearing life
    if any(tok in combined for tok in ("_life_", "D3_bearing_life", "D3_fatigue", "D3_fem_beam", "D3_shaft_dia_sanity", "stiffness")):
        target_shafts = [sk for sk in ("shaft_I", "shaft_II", "shaft_III") if sk in combined]
        if not target_shafts:
            target_shafts = ["shaft_I"]
        # Seed current actual bearing diameters before bumping if not yet in min_bearing_bores
        inp = repaired.setdefault("inputs", {})
        mb = dict(inp.get("min_bearing_bores") or {})
        # Try reading actual d_bearing from artifacts if available
        rep_out, action = _bump_shaft_bores(repaired, target_shafts, step_mm=5)
        if action:
            return "SHAFT_STIFFNESS_FATIGUE_OR_KEY", rep_out, action

    # 4. Gear stress, gear hub key, or thin root wall
    if any(tok in combined for tok in ("thin_root_wall", "key_breakout", "M09_contact", "M10_bending", "mesh iteration", "M16_flat_keys", "gear_2_hub", "gear_3_hub", "gear_4_hub")):
        inp = repaired.setdefault("inputs", {})
        cur = float(inp.get("face_width_coeff_psi_d", 0.9 if inp.get("gear_type") == "helical" else 0.8))
        if cur < 1.25:
            inp["face_width_coeff_psi_d"] = round(min(1.25, cur + 0.15), 2)
            repaired["ratios"] = [3.0, 3.4, 3.8, 4.2, 4.6, 5.0]
            return "GEAR_STRESS_OR_ROOT_WALL", repaired, f"increase_psi_d_to_{inp['face_width_coeff_psi_d']}"

    # 5. Drawing or artifact regen
    if any(tok in combined for tok in ("D7_", "D8_", "D9_", "artifact_or_beam")):
        return "DRAWING_OR_ARTIFACT_REGEN", repaired, "clean_regenerate_deliverables"

    # 6. Transient tool error (single clean retry)
    if gate.get("state") == "ERROR" and round_idx == 1:
        return "TRANSIENT_TOOL_ERROR", repaired, "clean_retry"

    return "UNRECOVERABLE_OR_EXHAUSTED", None, "no_safe_repair_available"


def run_autonomous_design_loop(
    job: dict[str, Any],
    out_dir: Path,
    *,
    mode: str = "nx",
    max_rounds: int = 4,
    task_file: Path | None = None,
    skip_nx_audit: bool = False,
    skip_dwg_audit: bool = False,
) -> dict[str, Any]:
    """Execute bounded design -> independent audit -> diagnose -> repair -> checkpoint/rollback loop."""
    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    case_id = str(job["id"])
    if not re.fullmatch(r"[\w-]+", case_id):
        raise ValueError("Unsafe case id")
    case_dir = out_root / case_id
    if case_dir.exists() and (case_dir.resolve() != case_dir or not (case_dir / ".course").is_file()):
        raise RuntimeError(f"Unmanaged output directory: {case_dir}")
    ckpt_root = out_root / f".checkpoints_{case_id}"
    if ckpt_root.exists():
        ckpt_root = out_root / f".checkpoints_{case_id}_{time.time_ns()}"
    ckpt_root.mkdir()

    user_locked_i1 = "i1_override" in (job.get("inputs") or {})
    work_job = json.loads(json.dumps(job))

    def _job_sig(cand: dict[str, Any]) -> str:
        return json.dumps(cand, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    seen_job_sigs: set[str] = {_job_sig(work_job)}
    max_r = max(1, min(5, int(max_rounds)))

    trace_rounds: list[dict[str, Any]] = []
    best_record: tuple[tuple[int, int, float], int, dict[str, Any], dict[str, Any] | None] | None = None
    final_gate: dict[str, Any] = {}
    final_audit: dict[str, Any] | None = None
    terminated_reason = "max_rounds_exhausted"

    for r_idx in range(1, max_r + 1):
        t0 = time.perf_counter()
        # Keep a complete, restorable snapshot. The worker archives prior invocations.
        if r_idx > 1:
            case_dir.rename(ckpt_root / f"round_{r_idx-1}" / "outputs")
        gate = worker((work_job, out_root, mode, VERSION, 1, 1))
        audit_rep: dict[str, Any] | None = None

        if mode == "nx" and case_dir.is_dir():
            # Seed min_bearing_bores from current selected bearings if not yet seeded
            eng_p = case_dir / "engineering.json"
            if eng_p.is_file():
                try:
                    eng_d = json.loads(eng_p.read_text(encoding="utf-8"))
                    sh_sum = eng_d.get("modules", {}).get("M11_shaft_design", {}).get("summary", {})
                    cur_mb = work_job.setdefault("inputs", {}).setdefault("min_bearing_bores", {})
                    for sk in ("shaft_I", "shaft_II", "shaft_III"):
                        if sk not in cur_mb and sk in sh_sum:
                            cur_mb[sk] = int(sh_sum[sk]["d_bearing_mm"])
                except Exception:
                    pass

            if (case_dir / "gate.json").is_file() and gate.get("state") in ("REVIEW", "QUALIFIED"):
                cmd = [sys.executable, str(AUDITOR_SCRIPT), "--case-dir", str(case_dir)]
                if task_file and task_file.is_file():
                    cmd.extend(["--task-file", str(task_file)])
                if skip_nx_audit:
                    cmd.append("--skip-nx-rerun")
                if skip_dwg_audit:
                    cmd.append("--skip-dwg-rerun")
                audit_proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, timeout=300)
                aud_p = case_dir / "independent_audit_report.json"
                if aud_p.is_file():
                    audit_rep = json.loads(aud_p.read_text(encoding="utf-8"))

        # Save checkpoint
        r_ckpt = ckpt_root / f"round_{r_idx}"
        r_ckpt.mkdir(parents=True, exist_ok=True)
        for fname in ("input.json", "gate.json", "independent_audit_report.json"):
            src = case_dir / fname
            if src.is_file():
                shutil.copy2(src, r_ckpt / fname)

        if mode in ("calc", "docs"):
            passed_round = (gate.get("state") == "REVIEW") and (not gate.get("failed"))
            score = 0.0  # Internal ranking only. No audit has been performed.
            crit = 0 if passed_round else max(1, len(gate.get("failed") or []))
        else:
            passed_round = bool(
                audit_rep and audit_proc.returncode == 0 and audit_rep.get("passed") is True
                and audit_rep.get("verdict") == "PASS" and audit_rep.get("total_score", 0) >= 95
                and audit_rep.get("critical_error_count") == 0 and gate.get("qualified") is True
                and gate.get("pending") == [] and gate.get("failed") == []
            )
            score = float(audit_rep.get("total_score", 0.0)) if audit_rep else 0.0
            crit = int(audit_rep.get("critical_error_count", 1)) if audit_rep else 1

        rank = (1 if passed_round else 0, -crit, score)
        if best_record is None or rank > best_record[0]:
            best_record = (rank, r_idx, gate, audit_rep)

        elapsed = round(time.perf_counter() - t0, 2)
        final_gate = gate
        final_audit = audit_rep

        if passed_round:
            trace_rounds.append({
                "round": r_idx,
                "state": gate.get("state"),
                "passed": True,
                "audit_score": score if audit_rep else None,
                "critical_errors": crit if audit_rep else None,
                "error_category": "NONE",
                "repair_action": None,
                "seconds": elapsed,
                "checkpoint_dir": str(r_ckpt),
            })
            terminated_reason = "passed_independent_audit" if audit_rep else "preview_completed"
            break

        cat, next_job, action = classify_and_plan_repair(
            gate, audit_rep, work_job, r_idx, user_locked_i1=user_locked_i1
        )
        trace_rounds.append({
            "round": r_idx,
            "state": gate.get("state"),
            "passed": False,
            "audit_score": score if audit_rep else None,
            "critical_errors": crit if audit_rep else None,
            "error_category": cat,
            "repair_action": action,
            "seconds": elapsed,
            "checkpoint_dir": str(r_ckpt),
        })

        if next_job is None:
            terminated_reason = action or cat
            break
        seen_job_sigs.add(_job_sig(work_job))
        next_sig = _job_sig(next_job)
        retry_once = r_idx == 1 and action in ("clean_retry", "clean_regenerate_deliverables")
        if next_sig in seen_job_sigs and not retry_once:
            terminated_reason = "stagnation_no_new_candidate"
            break
        if r_idx >= max_r:
            terminated_reason = action or cat
            break
        seen_job_sigs.add(next_sig)
        work_job = next_job

    overall_passed = bool(trace_rounds and trace_rounds[-1]["passed"])
    rollback_applied = False
    best_round_idx = best_record[1] if best_record else len(trace_rounds)
    if not overall_passed and best_record and best_round_idx != len(trace_rounds):
        case_dir.rename(ckpt_root / f"round_{len(trace_rounds)}" / "outputs")
        (ckpt_root / f"round_{best_round_idx}" / "outputs").rename(case_dir)
        final_gate, final_audit = best_record[2:]
        rollback_applied = True

    trace = {
        "case_id": case_id,
        "mode": mode,
        "max_rounds": max_r,
        "rounds_executed": len(trace_rounds),
        "final_passed": overall_passed,
        "final_status": "PASSED" if overall_passed else "FAILED_TERMINATED",
        "terminated_reason": terminated_reason,
        "best_round": best_round_idx,
        "rollback_applied": rollback_applied,
        "rounds": trace_rounds,
    }
    if case_dir.is_dir():
        (case_dir / "rework_trace.json").write_text(
            json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return {
        "trace": trace,
        "gate": final_gate,
        "audit_report": final_audit,
        "case_dir": str(case_dir),
    }
