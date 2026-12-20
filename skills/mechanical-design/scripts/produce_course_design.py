"""Stage 12D: Unified unattended course-design production entry point."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from autonomous_loop import compute_impact_propagation, run_autonomous_design_loop
from task_intake import intake_task


def produce(
    *,
    task_path: Path,
    out_dir: Path,
    case_id: str | None = None,
    mode: str = "nx",
    max_rework_rounds: int = 4,
    mutate_json: Path | None = None,
    ocr_text_override: str | None = None,
    skip_nx_audit: bool = False,
    skip_dwg_audit: bool = False,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    intake = intake_task(task_path, case_id=case_id, ocr_text_override=ocr_text_override)
    (out_root / "intake_report.json").write_text(
        json.dumps(intake, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if intake["status"] != "READY":
        return {
            "status": intake["status"],
            "exit_code": 2,
            "intake": intake,
            "seconds": round(time.perf_counter() - t0, 2),
        }

    job = intake["job"]
    loop_res = run_autonomous_design_loop(
        job,
        out_root,
        mode=mode,
        max_rounds=max_rework_rounds,
        task_file=task_path if task_path.suffix.lower() in (".md", ".txt") else None,
        skip_nx_audit=skip_nx_audit,
        skip_dwg_audit=skip_dwg_audit,
    )

    mutation_impact: dict[str, Any] | None = None
    if mutate_json and mutate_json.is_file() and loop_res["trace"]["final_passed"]:
        delta = json.loads(mutate_json.read_text(encoding="utf-8-sig"))
        old_inputs = dict(job["inputs"])
        mutated_job = json.loads(json.dumps(job))
        mutated_job["inputs"].update(delta.get("inputs", {} if "limits" in delta else delta))
        if "limits" in delta:
            mutated_job.setdefault("limits", {}).update(delta["limits"])
        mutation_impact = compute_impact_propagation(old_inputs, mutated_job["inputs"])
        loop_res = run_autonomous_design_loop(
            mutated_job,
            out_root,
            mode=mode,
            max_rounds=max_rework_rounds,
            task_file=None,
            skip_nx_audit=skip_nx_audit,
            skip_dwg_audit=skip_dwg_audit,
        )
        case_dir = Path(loop_res["case_dir"])
        (case_dir / "impact_propagation.json").write_text(
            json.dumps(mutation_impact, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    case_dir = Path(loop_res["case_dir"])
    aud = loop_res.get("audit_report") or {}
    gate = loop_res.get("gate") or {}
    passed = bool(loop_res["trace"]["final_passed"])
    manifest = {
        "product": "Mechanical Design Skill V1.0.1",
        "case_id": job["id"],
        "mode": mode,
        "status": "PASSED" if passed else "FAILED",
        "verdict": aud.get("verdict", "PREVIEW" if passed else "FAIL"),
        "total_score": aud.get("total_score"),
        "critical_error_count": aud.get("critical_error_count"),
        "rework_rounds": loop_res["trace"]["rounds_executed"],
        "manual_interventions": 0,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "gate_state": gate.get("state"),
        "qualified": gate.get("qualified", False),
        "mutation_impact": mutation_impact,
        "deliverables": {
            "case_dir": str(case_dir),
            "engineering_db": str(case_dir / "engineering.json"),
            "cad_assembly_prt": str(case_dir / "cad" / "gearbox_assembly.prt"),
            "drawings_5c_dir": str(case_dir / "drawings_5c"),
            "reports_dir": str(case_dir / "reports"),
            "audit_report": str(case_dir / "independent_audit_report.json"),
            "rework_trace": str(case_dir / "rework_trace.json"),
        },
    }
    for name, path in manifest["deliverables"].items():
        if not Path(path).exists():
            manifest["deliverables"][name] = None
    (case_dir / "DELIVERY_MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"status": manifest["status"], "exit_code": 0 if passed else 1, "manifest": manifest}


def main() -> int:
    ap = argparse.ArgumentParser(description="Unified Unattended Course-Design Production Entry Point")
    ap.add_argument("--task", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--id", default=None)
    ap.add_argument("--mode", choices=["nx", "docs", "calc"], default="nx")
    ap.add_argument("--max-rework-rounds", type=int, default=4)
    ap.add_argument("--mutate-json", type=Path, default=None)
    ap.add_argument("--skip-nx-audit", action="store_true")
    ap.add_argument("--skip-dwg-audit", action="store_true")
    args = ap.parse_args()

    res = produce(
        task_path=args.task,
        out_dir=args.out,
        case_id=args.id,
        mode=args.mode,
        max_rework_rounds=args.max_rework_rounds,
        mutate_json=args.mutate_json,
        skip_nx_audit=args.skip_nx_audit,
        skip_dwg_audit=args.skip_dwg_audit,
    )
    if res["exit_code"] == 2:
        print("INTAKE_NEEDS_USER_CONFIRMATION:", json.dumps(res["intake"]["must_confirm_from_user"], ensure_ascii=False))
    else:
        m = res["manifest"]
        print(
            f"PRODUCE_DONE: status={m['status']} verdict={m['verdict']} score={m['total_score'] if m['total_score'] is not None else 'N/A'} "
            f"crit={m['critical_error_count'] if m['critical_error_count'] is not None else 'N/A'} rounds={m['rework_rounds']} time={m['elapsed_seconds']}s"
        )
    return int(res["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
