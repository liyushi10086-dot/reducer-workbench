"""Stage 3 Oracle: 5-check engineering function verification for complete reducer assemblies."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def verify_assembly_5checks(case_dir: Path, rotation_json: Path | None = None) -> dict[str, Any]:
    case_dir = Path(case_dir).resolve()
    eng = json.loads((case_dir / "engineering.json").read_text(encoding="utf-8"))
    ir = json.loads((case_dir / "cad" / "interference_report.json").read_text(encoding="utf-8"))
    c = eng["cad_spec"]
    h = c["housing"]
    lube = eng["modules"]["M19_lubrication_sealing"]["summary"]

    # Check 1: Static interference & 100% required contacts
    pairs = ir.get("pairs", [])
    touch = set()
    overlaps = []
    for a, i, b, j, state in pairs:
        if state == "contact":
            touch.add((a, b))
            touch.add((b, a))
        elif state != "clear":
            overlaps.append([a, i, b, j, state])
    missing_contacts = []
    for a, b in c.get("required_contacts", []):
        if (a, b) not in touch:
            missing_contacts.append([a, b])
    c1_pass = ir.get("status") == "PASS" and not overlaps and not missing_contacts

    # Check 2: Dynamic 216-phase rotational meshing
    c2_info: dict[str, Any] = {"status": "SKIPPED_NO_ROTATION_JSON"}
    c2_pass = True
    if rotation_json is not None and Path(rotation_json).exists():
        rot_raw = json.loads(Path(rotation_json).read_text(encoding="utf-8"))
        rot = rot_raw.get("summary", rot_raw)
        c2_pass = rot.get("max_overlap_mm2", 1) == 0 and rot.get("min_gap_mm", 0) > 0
        c2_info = {
            "status": "PASS" if c2_pass else "FAIL",
            "positions": rot.get("positions"),
            "max_overlap_mm2": rot.get("max_overlap_mm2"),
            "min_gap_mm": rot.get("min_gap_mm"),
        }

    # Check 3: Axial disassembly path & bearing axial retention
    ar = c.get("assembly_review", {})
    paths = ar.get("paths", [])
    c3_pass = (
        not ar.get("failed")
        and bool(paths)
        and all(p.get("diametral_margin", -1) >= 0 for p in paths)
        and any(q.get("feature") in ("integral_pinion", "locating_shoulder", "sleeve_seat") for q in c["shafts"]["shaft_I"]["segments"])
        and all(
            any(q.get("feature") in ("locating_shoulder", "sleeve_seat", "thrust_land") for q in c["shafts"][sk]["segments"])
            for sk in ("shaft_II", "shaft_III")
        )
    )

    # Check 4: Lubrication oil bath consistency & vent/drain passages
    bath = h.get("oil_bath", {})
    rec_l = lube.get("recommended_oil_volume_L", 0.0)
    probes = ir.get("measurements", [])
    vent_probes = [p for p in probes if p[0] in ("housing_cover", "breather") and "vent" in p[1]]
    drain_probes = [p for p in probes if p[0] == "housing_base" and "drain" in p[1]]
    c4_pass = (
        bool(bath.get("shaft_clear"))
        and bool(bath.get("hub_clear"))
        and bath.get("min_litres", 1e9) <= rec_l <= bath.get("max_litres", -1e9)
        and rec_l >= bath.get("thermal_min_oil_volume_L", 0.0)
        and bool(vent_probes) and all(p[-1] == p[-2] for p in vent_probes)
        and bool(drain_probes) and all(p[-1] == p[-2] for p in drain_probes)
    )

    # Check 5: Fastener tool accessibility (socket clearance & foundation seats)
    socket_probes = [p for p in probes if "socket radius" in p[1]]
    foot_probes = [p for p in probes if p[1] in ("foot hole", "foot material")]
    c5_pass = (
        bool(socket_probes) and all(p[-1] == p[-2] for p in socket_probes)
        and bool(foot_probes) and all(p[-1] == p[-2] for p in foot_probes)
    )

    overall = c1_pass and c2_pass and c3_pass and c4_pass and c5_pass
    return {
        "case_id": case_dir.name,
        "status": "PASS" if overall else "FAIL",
        "checks": {
            "1_static_interference_and_contacts": {
                "status": "PASS" if c1_pass else "FAIL",
                "overlap_count": len(overlaps),
                "missing_contacts": missing_contacts,
                "total_pairs": len(pairs),
            },
            "2_rotational_mesh_clearance": c2_info,
            "3_axial_disassembly_and_retention": {
                "status": "PASS" if c3_pass else "FAIL",
                "path_count": len(paths),
                "review_failed": ar.get("failed", []),
            },
            "4_lubrication_and_oil_passages": {
                "status": "PASS" if c4_pass else "FAIL",
                "recommended_L": rec_l,
                "oil_range_L": [round(bath.get("min_litres", 0.0), 4), round(bath.get("max_litres", 0.0), 4)],
                "vent_probes": len(vent_probes),
                "drain_probes": len(drain_probes),
            },
            "5_fastener_tool_accessibility": {
                "status": "PASS" if c5_pass else "FAIL",
                "socket_probes": len(socket_probes),
                "foot_probes": len(foot_probes),
            },
        },
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: verify_assembly_5checks.py <case_dir> [rotation.json]")
        return 2
    case_dir = Path(sys.argv[1])
    rot = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    res = verify_assembly_5checks(case_dir, rot)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
