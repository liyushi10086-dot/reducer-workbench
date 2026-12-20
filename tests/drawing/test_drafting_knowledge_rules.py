"""Stage 15.2 tests for mechanical-drafting-expert skill, page provenance, and executable rules."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "mechanical-drafting-expert"
RULES_DIR = SKILL_DIR / "rules"
sys.path.insert(0, str(RULES_DIR))

from rule_evaluator import (  # noqa: E402
    check_active_gb_standards,
    check_bearing_fit_notation,
    check_bolt_bom_naming,
    check_bom_balloon_coverage,
    check_datum_aligned_with_dimline,
    check_gear_shaft_fit_notation,
    check_general_roughness_note,
    check_leader_crossings,
    check_stacked_deviation_syntax,
    has_closed_dimension_chain,
    lookup_center_distance_tol_mm,
    lookup_keyway_depth_tol,
)

BOOK_MAX_PAGES = {
    "机械制图手册第5版": 684,
    "最新标准机械图图集": 260,
    "机械设计课程设计2016": 256,
}


def test_skill_md_is_concise_and_references_exist() -> None:
    skill_md = SKILL_DIR / "SKILL.md"
    assert skill_md.is_file()
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 220, f"SKILL.md too long: {len(lines)} lines"
    refs_dir = SKILL_DIR / "references"
    assert len(list(refs_dir.glob("*.md"))) >= 9


def test_rule_coverage_and_schema() -> None:
    rules_doc = json.loads((RULES_DIR / "drafting_rules.json").read_text(encoding="utf-8"))
    rules = rules_doc["rules"]
    assert len(rules) >= 48
    seen_ids: set[str] = set()
    req_keys = {
        "rule_id",
        "domain",
        "source",
        "engineering_principle",
        "applicability_and_exceptions",
        "positive_example",
        "negative_example",
        "executable_rule",
        "test_id",
    }
    for r in rules:
        assert req_keys.issubset(r.keys()), f"Missing keys in {r.get('rule_id')}"
        assert r["rule_id"] not in seen_ids
        seen_ids.add(r["rule_id"])
        src = r["source"]
        assert src["book"] in BOOK_MAX_PAGES, f"Unknown book: {src['book']}"
        assert 1 <= int(src["page"]) <= BOOK_MAX_PAGES[src["book"]], f"Invalid page in {r['rule_id']}"
        assert str(src["active_gb_standard"]).strip()
        assert not check_active_gb_standards(src["active_gb_standard"]), f"Deprecated GB in {r['rule_id']}"
        for field in ("engineering_principle", "applicability_and_exceptions", "positive_example", "negative_example", "test_id"):
            assert str(r[field]).strip(), f"Empty {field} in {r['rule_id']}"


def test_bearing_vs_gear_fit_notation() -> None:
    # Rolling bearings: single-sided tolerance ONLY
    assert check_bearing_fit_notation("φ35 k6") is True
    assert check_bearing_fit_notation("φ72 H7") is True
    assert check_bearing_fit_notation("φ35 H7/k6") is False
    assert check_bearing_fit_notation("φ72 H7/js6") is False
    # Gear-to-shaft: bilateral fit required
    assert check_gear_shaft_fit_notation("φ53 H7/r6") is True
    assert check_gear_shaft_fit_notation("φ53 H7/k6") is True
    assert check_gear_shaft_fit_notation("φ53 k6") is False


def test_center_distance_tolerance_lookup() -> None:
    assert lookup_center_distance_tol_mm(97.12) == 0.027
    assert lookup_center_distance_tol_mm(140.0) == 0.032
    assert lookup_center_distance_tol_mm(220.0) == 0.036


def test_keyway_depth_tolerance_lookup() -> None:
    assert lookup_keyway_depth_tol(8, is_hub=False) == (0.0, -0.2)
    assert lookup_keyway_depth_tol(16, is_hub=True) == (0.2, 0.0)


def test_closed_dimension_chain_detection() -> None:
    closed = [{"len": 55}, {"len": 25}, {"len": 120}]
    open_ref = [{"len": 55}, {"len": 25}, {"len": 120, "is_reference": True}]
    assert has_closed_dimension_chain(closed, has_overall_dim=True) is True
    assert has_closed_dimension_chain(open_ref, has_overall_dim=True) is False


def test_general_roughness_note() -> None:
    assert check_general_roughness_note("其余 Ra 12.5 (√)") is True
    assert check_general_roughness_note("√(√)") is False
    assert check_general_roughness_note("") is False


def test_datum_alignment_with_dimline() -> None:
    assert check_datum_aligned_with_dimline((200.0, 145.0), 200.0, is_vertical_dim=True) is True
    assert check_datum_aligned_with_dimline((212.0, 145.0), 200.0, is_vertical_dim=True) is False


def test_bom_balloon_full_coverage() -> None:
    res_ok = check_bom_balloon_coverage([1, 2, 3, 4], [4, 2, 1, 3])
    assert res_ok["passed"] is True
    res_bad = check_bom_balloon_coverage(list(range(1, 40)), list(range(1, 19)))
    assert res_bad["passed"] is False and len(res_bad["missing"]) == 21


def test_balloon_leader_zero_crossings() -> None:
    clean = [((0.0, 0.0), (0.0, 20.0)), ((20.0, 0.0), (20.0, 20.0))]
    crossed = [((0.0, 0.0), (20.0, 20.0)), ((0.0, 20.0), (20.0, 0.0))]
    assert check_leader_crossings(clean) == 0
    assert check_leader_crossings(crossed) == 1


def test_active_gb_standards_check() -> None:
    assert check_active_gb_standards("未注尺寸公差按 GB/T 1804-m，几何公差按 GB/T 1182-2018") == []
    assert len(check_active_gb_standards("按 GB/T 1182-2008 与 GB/T 3077-1999 执行")) == 2
    assert len(check_active_gb_standards("按 GB/T 5014-2003 与 GB/T 5783-2016 执行")) == 2


def test_stacked_deviation_syntax() -> None:
    assert check_stacked_deviation_syntax(r"58{\H0.72x;\S0^ -0.2;}") is True
    assert check_stacked_deviation_syntax(r"69.4{\H0.72x;\S+0.2^ 0;}") is True
    assert check_stacked_deviation_syntax("58 (0/-0.2)") is False
    assert check_stacked_deviation_syntax(r"58{\H0.72x;\S0＾-0.2;}") is False


def test_bolt_bom_naming() -> None:
    assert check_bolt_bom_naming("GB/T 5783-2025", "全螺纹六角头螺栓") is True
    assert check_bolt_bom_naming("GB/T 5783-2025", "六角头螺钉") is False
    assert check_bolt_bom_naming("GB/T 70.1-2008", "内六角圆柱头螺钉") is True
