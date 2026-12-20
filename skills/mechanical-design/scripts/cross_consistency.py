"""Stage 12A.8: Cross-artifact consistency verifier across calculation DB, CAD spec, BOM, Stage 5C drawings, and PDF report."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pymupdf as fitz


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def verify_cross_artifact_consistency(case_dir: Path) -> dict[str, Any]:
    """Verify exact data consistency across engineering.json, cad_spec, bom.json, Stage 5C drawings, and PDF report."""
    case = Path(case_dir)
    eng = _read_json(case / "engineering.json")
    cad = _read_json(case / "cad" / "gearbox_cad_spec.json")
    bom = _read_json(case / "bom.json")
    trace = _read_json(case / "source_traceability.json") if (case / "source_traceability.json").exists() else {}
    tol = _read_json(case / "tolerance_and_reliability.json") if (case / "tolerance_and_reliability.json").exists() else {}

    mods = eng["modules"]
    m01 = mods["M01_motor_selection"]["summary"]
    m08 = mods["M08_gear_geometry"]["summary"]
    m11 = mods["M11_shaft_design"]["summary"]
    m14 = mods["M14_bearing_selection"]["summary"]
    m19 = mods["M19_lubrication_sealing"]["summary"]

    checks: list[dict[str, Any]] = []

    def add_check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    # 1. Center distances & modules & teeth match engineering <-> cad_spec
    s1, s2 = m08["stage1"], m08["stage2"]
    add_check(
        "center_distances_match",
        math.isclose(cad["a1"], s1["a_mm"], abs_tol=1e-2) and math.isclose(cad["a2"], s2["a_mm"], abs_tol=1e-2),
        f"cad=({cad['a1']}, {cad['a2']}), eng=({s1['a_mm']}, {s2['a_mm']})",
    )
    add_check(
        "gear_teeth_and_modules_match",
        (
            cad["gears"]["gear_1"]["z"] == s1["z1"]
            and cad["gears"]["gear_2"]["z"] == s1["z2"]
            and cad["gears"]["gear_3"]["z"] == s2["z1"]
            and cad["gears"]["gear_4"]["z"] == s2["z2"]
            and math.isclose(cad["gears"]["gear_1"]["mn"], s1["mn_mm"], abs_tol=1e-4)
            and math.isclose(cad["gears"]["gear_4"]["mn"], s2["mn_mm"], abs_tol=1e-4)
        ),
    )

    # 2. Helical gear hand consistency (intermediate shaft gears share hand)
    if m08["gear_type"] == "helical":
        h1 = cad["gears"]["gear_1"].get("helix_hand")
        h2 = cad["gears"]["gear_2"].get("helix_hand")
        h3 = cad["gears"]["gear_3"].get("helix_hand")
        h4 = cad["gears"]["gear_4"].get("helix_hand")
        add_check(
            "helical_hand_consistency",
            (h1 == "RH" and h2 == "LH" and h3 == "LH" and h4 == "RH"),
            f"hands=({h1}, {h2}, {h3}, {h4})",
        )
    else:
        add_check("helical_hand_consistency", True, "spur")

    # 3. Bearing designations & journal diameters match M14 <-> cad_spec <-> BOM
    bom_by_item = {row["item"]: row for row in bom}
    brg_ok = True
    for sk in ("shaft_I", "shaft_II", "shaft_III"):
        des_eng = m14["selected"][sk]["designation"]
        des_cad = cad["bearings"][sk][0]["designation"]
        d_eng = m11[sk]["d_bearing_mm"]
        d_cad = cad["bearings"][sk][0]["d"]
        bom_entry = bom_by_item.get(f"{sk}_bearing", {})
        des_bom = bom_entry.get("spec", {}).get("designation") if isinstance(bom_entry.get("spec"), dict) else None
        if not (des_eng == des_cad == des_bom and math.isclose(d_eng, d_cad, abs_tol=1e-3)):
            brg_ok = False
    add_check("bearings_and_journals_match", brg_ok)

    # 4. Motor & oil volume match BOM & cad_spec
    motor_model = m01["motor"]["model"]
    bom_motor = bom_by_item.get("motor", {}).get("spec", {}).get("model")
    add_check("motor_bom_match", motor_model == bom_motor, f"eng={motor_model}, bom={bom_motor}")

    oil_eng = m19.get("recommended_oil_volume_L")
    oil_cad = cad.get("housing", {}).get("oil_bath", {}).get("recommended_oil_volume_L")
    if oil_eng is not None and oil_cad is not None:
        add_check("oil_volume_match", math.isclose(float(oil_eng), float(oil_cad), abs_tol=1e-3))

    # 5. Traceability & tolerance reports present and passed
    if trace:
        add_check("traceability_verified", bool(trace.get("all_sources_verified")))
    if tol:
        add_check("tolerance_verified", bool(tol.get("passed")))

    # 6. Stage 5C drawings audit consistency if present
    s5c_path = case / "drawings_5c" / "stage5c_audit.json"
    if s5c_path.exists():
        s5c = _read_json(s5c_path)
        rows = s5c.get("rows", [])
        core = {"assembly","shaft_I","gear_4"}
        design = cad["housing"].get("support_design")
        caps = {"endcap_through","endcap_blind"}
        if design:
            ends = [end for seat in design["supports"] for end in seat["ends"]]
            caps = {("endcap_through_" if e["through"] else "endcap_blind_")+e["code"] for e in ends}
            add_check("cap_bom",len(caps)==6 and all(
                bom_by_item.get(e["code"],{}).get("spec")==e and bom_by_item[e["code"]]["qty"]==1 for e in ends))
            for seat in design["supports"]:
                for end in seat["ends"]:
                    for idx,(dx,dy) in enumerate(seat["holes"],1):
                        name = f"cap_screw_{end['code']}_{idx}"
                        screw = cad["hardware"].get(name,{})
                        add_check(name, bool(screw) and screw == bom_by_item.get(name,{}).get("spec")
                                  and screw["axis"]==seat["axis"]+dx and screw["y"]==dy
                                  and screw["z"]==end["outside"] and screw["direction"]==end["sign"])
        full = core | {"shaft_II","shaft_III","housing_base","housing_cover"} | caps
        keys = {r.get("sheet_key") for r in rows}
        s5c_ok = (s5c.get("summary", {}).get("failed", 1) == 0 and len(keys)==len(rows)
                  and keys in (core,full))
        for r in rows:
            if design and r.get("sheet_key") in caps:
                details=r["compose"]["details"]
                code = r["sheet_key"].rsplit("_",1)[-1]
                s5c_ok &= any(e["code"]==code and e==details.get("cap_geometry") and
                              seat["holes"]==details.get("hole_offsets")
                              for seat in design["supports"] for e in seat["ends"])
            ver = r.get("verify", {})
            if ver.get("status") != "PASS":
                s5c_ok = False
        add_check("stage5c_drawings_consistent", s5c_ok, f"rows={len(rows)}")

    # 7. PDF report text contains key numbers from engineering.json
    pdf_files = list((case / "reports").glob("*_report.pdf")) if (case / "reports").exists() else []
    if pdf_files:
        with fitz.open(pdf_files[0]) as doc:
            pdf_text = "\n".join(page.get_text() for page in doc)
        must_contain = [
            motor_model,
            m14["selected"]["shaft_I"]["designation"],
            m14["selected"]["shaft_II"]["designation"],
            m14["selected"]["shaft_III"]["designation"],
            f"{s1['a_mm']:.2f}" if abs(s1["a_mm"] - round(s1["a_mm"])) > 1e-3 else f"{int(round(s1['a_mm']))}",
            f"{s2['a_mm']:.2f}" if abs(s2["a_mm"] - round(s2["a_mm"])) > 1e-3 else f"{int(round(s2['a_mm']))}",
        ]
        missing_tokens = [tok for tok in must_contain if tok not in pdf_text]
        add_check("pdf_report_matches_db", len(missing_tokens) == 0, f"missing={missing_tokens}")

    passed = all(c["passed"] for c in checks)
    return {
        "version": "1.0",
        "passed": passed,
        "total_checks": len(checks),
        "passed_checks": sum(1 for c in checks if c["passed"]),
        "failed_checks": [c["check"] for c in checks if not c["passed"]],
        "checks": checks,
    }
