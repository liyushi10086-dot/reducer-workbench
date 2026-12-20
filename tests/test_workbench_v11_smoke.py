"""Self-contained smoke test for Reducer Course-Design Workbench v1.1 release."""
from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.course_design_workbench import server  # noqa: E402


def test_standalone_v11_workbench_smoke(tmp_path: Path, monkeypatch) -> None:
    jobs_root = tmp_path / "jobs"
    monkeypatch.setattr(server, "WORKBENCH_ROOT", jobs_root)
    monkeypatch.setattr(server, "UPLOADS_DIR", jobs_root / "_uploads")
    monkeypatch.setattr(server, "_JOBS", {})

    client = TestClient(server.app)

    # 1. Home page & env
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "二级圆柱齿轮减速器课程设计一键工作台" in r_home.text
    assert "v1.1" in r_home.text

    r_env = client.get("/api/env")
    assert r_env.status_code == 200
    env = r_env.json()
    assert env["version"] == "1.1.0"
    assert env["recommended_mode"] in ("nx", "docs")

    # 2. Presets & v1.1 knowledge
    r_presets = client.get("/api/presets")
    assert r_presets.status_code == 200 and len(r_presets.json()) == 3

    r_kn = client.get("/api/v11/knowledge")
    assert r_kn.status_code == 200
    kn = r_kn.json()
    assert kn["rules"]["rule_count"] >= 48
    assert len(kn["checklist_domains"]) == 7
    assert len(kn["gb_standards"]) >= 12

    # 3. Quick check (bad + good)
    r_bad = client.post("/api/v11/quick-check", json={
        "text": "六角头螺钉 M10×30 GB/T 5783-2016\n滚动轴承 φ35 H7/k6\n√(√)"
    })
    assert r_bad.status_code == 200 and r_bad.json()["passed"] is False

    r_good = client.post("/api/v11/quick-check", json={
        "text": r"全螺纹六角头螺栓 M10×30 GB/T 5783-2025" + "\n其余 Ra 12.5 (√)\n" + r"58{\H0.72x;\S0^ -0.2;}"
    })
    assert r_good.status_code == 200 and r_good.json()["passed"] is True

    # 4. Intake from bundled example
    sample = ROOT / "examples" / "sample_vbelt_spur.md"
    r_in = client.post("/api/intake", files={"file": (sample.name, sample.read_bytes(), "text/markdown")})
    assert r_in.status_code == 200
    assert r_in.json()["status"] == "READY"

    # 5. Generate full docs preview (no NX / AutoCAD required!)
    preset = r_presets.json()[1]
    r_gen = client.post("/api/generate", json={
        "case_id": "SMOKE_VBELT_SPUR",
        "mode": "docs",
        "out_dir": str(tmp_path / "out"),
        "inputs": preset["inputs"],
        "limits": preset["limits"],
    })
    assert r_gen.status_code == 200
    job_id = r_gen.json()["job_id"]

    snap = {}
    for _ in range(120):
        snap = client.get(f"/api/jobs/{job_id}").json()
        if snap["status"] != "running":
            break
        time.sleep(0.25)

    assert snap["status"] == "passed", snap.get("log_tail", "")
    assert snap["summary"]["traceability_verified"] is True
    assert snap["summary"]["metrics"]["vbelt"]["K_A"] == 1.1

    # 6. Download ZIP deliverable
    r_zip = client.get(f"/api/jobs/{job_id}/zip")
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith("DELIVERY_MANIFEST.json") for n in names)
        assert any(n.endswith("_report.pdf") for n in names)
        assert any(n.endswith("_report.docx") for n in names)
