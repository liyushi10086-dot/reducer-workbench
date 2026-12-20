"""FastAPI backend for the foolproof local two-stage cylindrical gear reducer workbench."""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import math
from contextlib import asynccontextmanager
from urllib.parse import quote

import psutil
from fastapi.exceptions import RequestValidationError
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
def _resolve_runner_python() -> Path:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        cand = REPO_ROOT / rel
        if cand.is_file():
            return cand
    return Path(sys.executable)


VENV_PY = _resolve_runner_python()
PRODUCE_SCRIPT = REPO_ROOT / "skills" / "mechanical-design" / "scripts" / "produce_course_design.py"
WORKBENCH_ROOT = REPO_ROOT / "workbench_outputs"
UPLOADS_DIR = WORKBENCH_ROOT / "_uploads"
STATIC_DIR = Path(__file__).resolve().parent / "static"

sys.path.insert(0, str(REPO_ROOT / "skills" / "mechanical-design" / "scripts"))
from task_intake import intake_task  # noqa: E402

_OWNER = uuid.uuid4().hex


@asynccontextmanager
async def lifespan(app):
    with _JOBS_LOCK:
        _load_history()
    yield


app = FastAPI(lifespan=lifespan, title="二级圆柱齿轮减速器课程设计一键工作台", version="1.1.0")

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}

STAGES = [
    "需求解析与参数核验",
    "19模块机械设计计算",
    "NX 12三维建模与装配干涉检查",
    "AutoCAD 5C国标出图",
    "Word/PDF说明书生成",
    "独立10域工程验收",
]


def _detect_env() -> dict[str, Any]:
    nx_candidates: list[Path] = []
    if os.environ.get("AUTOLAB_NX_EXE"):
        nx_candidates.append(Path(os.environ["AUTOLAB_NX_EXE"]))
    if os.environ.get("UGII_BASE_DIR"):
        nx_candidates.append(Path(os.environ["UGII_BASE_DIR"]) / "NXBIN" / "run_journal.exe")
    for drive in ("C:", "D:", "E:"):
        nx_candidates.append(Path(f"{drive}\\Program Files\\Siemens\\NX 12.0\\NXBIN\\run_journal.exe"))
    nx_exe = next((str(p) for p in nx_candidates if p.is_file()), None)
    from training.drafting_lab.autocad_paths import find_accore
    acad_p = find_accore()
    nx_ok = nx_exe is not None
    acad_ok = acad_p.is_file()
    return {
        "version": "1.1.0",
        "venv_ok": VENV_PY.is_file(),
        "venv_python": str(VENV_PY),
        "python_exe": str(VENV_PY),
        "nx12_ok": nx_ok,
        "nx12_exe": nx_exe,
        "autocad_ok": acad_ok,
        "autocad_exe": str(acad_p) if acad_ok else None,
        "recommended_mode": "nx" if (nx_ok and acad_ok) else "docs",
        "default_out_dir": str(WORKBENCH_ROOT),
    }


def _infer_stage(case_dir: Path, log_text: str, mode: str, status: str) -> int:
    if status == "passed":
        return {"nx": 5, "docs": 4, "calc": 1}[mode]
    if not case_dir.is_dir():
        return 0
    if mode in ("calc", "docs"):
        if (case_dir / "engineering.json").is_file() or (case_dir / "reports").is_dir():
            return 4 if mode == "docs" else 1
        return int((case_dir / "input.json").is_file())
    if (case_dir / "independent_audit_report.json").is_file():
        return 5
    if (case_dir / "reports").is_dir() and any((case_dir / "reports").glob("*.pdf")):
        return 4
    if (case_dir / "drawings_5c").is_dir() and any((case_dir / "drawings_5c").glob("*.dwg")):
        return 3
    if (case_dir / "cad" / "gearbox_assembly.prt").is_file():
        return 2
    if (case_dir / "engineering.json").is_file():
        return 1
    return 0


def _collect_summary(case_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not case_dir.is_dir():
        return out

    def _read(rel: str) -> Any:
        p = case_dir / rel
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None
        return None

    manifest = _read("DELIVERY_MANIFEST.json") or {}
    audit = _read("independent_audit_report.json") or {}
    eng = _read("engineering.json") or {}
    tr = _read("source_traceability.json") or {}
    gate = _read("gate.json") or {}
    imp = _read("impact_propagation.json")

    mods = eng.get("modules", {})
    m01 = (mods.get("M01_motor_selection") or {}).get("summary", {})
    m03 = (mods.get("M03_ratio_allocation") or {}).get("summary", {})
    m05 = (mods.get("M05_shaft_speeds") or {}).get("summary", {})
    m08 = (mods.get("M08_gear_geometry") or {}).get("summary", {})
    m14 = (mods.get("M14_bearing_selection") or {}).get("summary", {})

    drawings = sorted(
        f"drawings_5c/{p.name}"
        for p in ((case_dir / "drawings_5c").glob("*.png") if (case_dir / "drawings_5c").is_dir() else [])
    )
    reports = sorted(
        f"reports/{p.name}"
        for p in ((case_dir / "reports").iterdir() if (case_dir / "reports").is_dir() else [])
        if p.is_file() and p.suffix.lower() in (".pdf", ".docx", ".xlsx")
    )

    vb = m03.get("vbelt")
    s1 = m08.get("stage1", {})
    s2 = m08.get("stage2", {})
    sel_b = m14.get("selected", {})
    out.update({
        "manifest": manifest,
        "audit": audit,
        "gate_state": gate.get("state"),
        "qualified": bool(gate.get("qualified")),
        "traceability_verified": bool(tr.get("all_sources_verified")),
        "impact_propagation": imp,
        "drawings": drawings,
        "reports": reports,
        "metrics": {
            "motor": m01.get("motor", {}),
            "i_total": m03.get("i_total"),
            "i_reducer": m03.get("i_reducer"),
            "i1": m03.get("i1"),
            "i2": m03.get("i2"),
            "n_III_rpm": m05.get("n_III"),
            "n_w_rpm": m01.get("n_w_rpm"),
            "vbelt": {
                "belt_type": vb.get("belt_type"),
                "z": vb.get("z"),
                "K_A": vb.get("K_A", vb.get("KA")),
                "i_actual": vb.get("i_actual"),
                "Fp_N": vb.get("Fp_N"),
            } if isinstance(vb, dict) else None,
            "stage1": {
                "mn_mm": s1.get("mn_mm"), "z1": s1.get("z1"), "z2": s1.get("z2"),
                "a_mm": s1.get("a_mm"), "beta_deg": s1.get("beta_deg"),
                "Wk1": (s1.get("inspection_1") or {}).get("W_k_mm"),
            },
            "stage2": {
                "mn_mm": s2.get("mn_mm"), "z1": s2.get("z1"), "z2": s2.get("z2"),
                "a_mm": s2.get("a_mm"), "beta_deg": s2.get("beta_deg"),
                "Wk4": (s2.get("inspection_2") or {}).get("W_k_mm"),
            },
            "bearings": {
                k: (sel_b.get(k) or {}).get("designation")
                for k in ("shaft_I", "shaft_II", "shaft_III")
            },
        },
    })
    return out


class GenerateRequest(BaseModel):
    case_id: str | None = Field(default=None, validation_alias=AliasChoices("case_id", "id"))
    mode: str = "nx"
    out_dir: str | None = None
    inputs: dict[str, Any]
    limits: dict[str, Any] = Field(default_factory=dict)
    school_profile: dict[str, Any] | None = None
    description: str = "Workbench Task"
    source_text: str | None = None
    ratios: list[float] | None = None
    chapters: list[str] | None = None
    standard: str | None = None
    discipline: str | None = None
    data_origin: str | None = None
    mutation: dict[str, Any] | None = None
    max_rework_rounds: int = 4


class MutateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    belt_force_N: float | None = None
    belt_speed_ms: float | None = None
    drum_diameter_mm: float | None = None
    service_life_h: float | None = None
    helix_angle_deg: float | None = None
    vbelt_KA: float | None = None
    mode: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_booleans(cls, value):
        if isinstance(value, bool):
            raise ValueError("不能使用布尔值")
        return value


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    fields = "、".join(str(error["loc"][-1]) for error in exc.errors())
    return JSONResponse(status_code=400, content={"detail": f"请检查参数的格式和必填项（{fields}）"})


def _validate(inputs, limits, mode):
    if mode not in {"nx", "docs", "calc"}:
        raise HTTPException(400, "生成模式必须为 nx、docs 或 calc")

    def positive(key, label, values):
        val = values.get(key)
        try:
            number = float(val)
        except (ValueError, TypeError, OverflowError):
            number = 0.0
        if isinstance(val, bool) or not math.isfinite(number) or number <= 0:
            raise HTTPException(400, f"{label}（{key}）必须为有限正数")
        values[key] = number
        return number

    for key, label in (("belt_force_N", "运输带拉力"), ("belt_speed_ms", "运输带速度"),
                       ("drum_diameter_mm", "滚筒直径"), ("service_life_h", "设计寿命")):
        positive(key, label, inputs)
    if inputs.get("gear_type") == "helical":
        if not 8 <= positive("helix_angle_deg", "螺旋角", inputs) <= 20:
            raise HTTPException(400, "斜齿螺旋角必须在 8° 到 20° 之间")
    elif inputs.get("gear_type") != "spur" or inputs.get("helix_angle_deg", 0) != 0:
        raise HTTPException(400, "请选择直齿或斜齿，直齿螺旋角应为零")
    if inputs.get("front_drive", "direct") not in ("direct", "vbelt"):
        raise HTTPException(400, "请选择直联或前置 V 带传动")
    if "i_vbelt" in inputs and not 1.5 <= positive("i_vbelt", "V 带传动比", inputs) <= 5:
        raise HTTPException(400, "V 带传动比 i_vbelt 必须在 1.5 到 5 之间")
    if "vbelt_KA" in inputs and positive("vbelt_KA", "V 带工况系数", inputs) > 3:
        raise HTTPException(400, "V 带工况系数 vbelt_KA 不得超过 3")
    limits.setdefault("speed_error_pct", 5.0)
    for key in ("speed_error_pct", "center_sum_mm", "motor_kW"):
        if key in limits:
            positive(key, "设计限制", limits)


_META = "workbench_job_meta.json"


def _save_json(path, data):
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def _persist(job):
    root = Path(job["out_root"])
    _save_json(root / _META, job)
    if root.parent != WORKBENCH_ROOT or root.name != job["job_id"]:
        # Keep a locator for custom output paths. The task directory owns the record.
        _save_json(WORKBENCH_ROOT / (job["job_id"] + ".json"), str(root))


def _finish(job, rc):
    case = Path(job["case_dir"])
    if job.get("impact_propagation") is not None and case.is_dir():
        _save_json(case / "impact_propagation.json", job["impact_propagation"])
        manifest_path = case / "DELIVERY_MANIFEST.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text("utf-8"))
            manifest["mutation_impact"] = job["impact_propagation"]
            _save_json(manifest_path, manifest)
    summary = _collect_summary(case)
    ok = rc in (None, 0) and summary.get("manifest", {}).get("status") == "PASSED"
    if job["mode"] == "nx":
        audit = summary.get("audit", {})
        ok = (ok and summary.get("qualified") and audit.get("passed") is True
              and audit.get("critical_error_count") == 0 and audit.get("total_score", 0) >= 95)
    status = "passed" if ok else "failed"
    job.update(status=status, returncode=rc, summary=summary,
               elapsed_seconds=round(time.time() - job["started_at"], 2),
               stage_idx=_infer_stage(case, "", job["mode"], status))
    _persist(job)


def _load_history():
    """Called under _JOBS_LOCK. Never replace a live runner with a stale snapshot."""
    for path in WORKBENCH_ROOT.glob("*"):
        job_id = path.stem
        if not re.fullmatch(r"[\w-]+_[0-9a-f]{6}", job_id):
            continue
        current = _JOBS.get(job_id)
        if current and (current["status"] != "running" or current.get("owner") == _OWNER):
            continue
        try:
            root = Path(json.loads(path.read_text("utf-8"))) if path.suffix == ".json" else path
            job = json.loads((root / _META).read_text("utf-8"))
            case_id = job["case_id"]
            if (job["job_id"] != job_id or not re.fullmatch(r"[\w-]+", case_id)
                    or Path(job["out_root"]) != root or Path(job["case_dir"]) != root / case_id
                    or Path(job["log_path"]) != root / "workbench_job.log"
                    or not (root / case_id).resolve().is_relative_to(root.resolve())
                    or job["status"] not in ("running", "failed", "passed")
                    or job["mode"] not in ("docs", "nx", "calc")
                    or not isinstance(job["summary"], dict)
                    or not isinstance(job["started_at"], (int, float))
                    or "elapsed_seconds" not in job):
                continue
            if job["status"] == "running" and job.get("owner") != _OWNER:
                # The CLI may survive an HTTP server restart. Guard against PID reuse.
                try:
                    running = bool(job.get("pid")) and psutil.Process(job["pid"]).create_time() == job["created"]
                except psutil.NoSuchProcess:
                    running = False
                if not running:
                    _finish(job, None)
                else:
                    job["elapsed_seconds"] = round(time.time() - job["started_at"], 2)
                    job["stage_idx"] = _infer_stage(root / case_id, "", job["mode"], "running")
            _JOBS[job_id] = job
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue


def _get_job(job_id):
    with _JOBS_LOCK:
        _load_history()
        if job_id not in _JOBS:
            raise HTTPException(404, "找不到该任务")
        return dict(_JOBS[job_id])


def _run_job(job):
    log_path = Path(job["log_path"])
    cmd = [
        str(VENV_PY), str(PRODUCE_SCRIPT), "--task", job["task_json"],
        "--out", job["out_root"], "--id", job["case_id"], "--mode", job["mode"],
        "--max-rework-rounds", str(job["max_rework_rounds"]),
    ]
    try:
        with log_path.open("w", encoding="utf-8") as log:
            env = dict(os.environ, PYTHONPATH=str(REPO_ROOT), PYTHONIOENCODING="utf-8")
            with subprocess.Popen(cmd, cwd=REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT) as proc:
                with _JOBS_LOCK:
                    try:
                        job.update(pid=proc.pid, created=psutil.Process(proc.pid).create_time())
                        _persist(job)
                    except psutil.NoSuchProcess:
                        pass
                while proc.poll() is None:
                    time.sleep(0.3)
                    with _JOBS_LOCK:
                        job["elapsed_seconds"] = round(time.time() - job["started_at"], 2)
                        job["stage_idx"] = _infer_stage(Path(job["case_dir"]), "", job["mode"], "running")
        with _JOBS_LOCK:
            _finish(job, proc.returncode)
    except Exception as exc:
        with _JOBS_LOCK:
            job.update(status="failed", error=f"生成任务异常：{exc}",
                       elapsed_seconds=round(time.time() - job["started_at"], 2))
            _persist(job)
        with log_path.open("a", encoding="utf-8") as log:
            print(job["error"], file=log)


def _start_job(req: GenerateRequest) -> dict[str, Any]:
    raw_id = req.case_id or f"COURSE_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    case_id = re.sub(r"[^\w-]+", "_", raw_id).strip("_") or "COURSE_01"
    if len(case_id) > 80 or re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", case_id):
        raise HTTPException(400, "任务编号过长或为系统保留名称")
    job_id = f"{case_id}_{uuid.uuid4().hex[:6]}"
    task = req.model_dump(exclude={"case_id", "out_dir", "mode", "mutation", "max_rework_rounds"}, exclude_none=True)
    task["id"] = case_id
    inputs, limits = task["inputs"], task["limits"]
    impact = None
    if req.mutation:
        delta = req.mutation
        changes = delta.get("inputs", {} if "limits" in delta else delta)
        if not isinstance(changes, dict) or not isinstance(delta.get("limits", {}), dict):
            raise HTTPException(400, "改参内容格式不正确")
        inputs.update(changes)
        limits.update(delta.get("limits", {}))
    _validate(inputs, limits, req.mode)
    if req.mutation:
        from autonomous_loop import compute_impact_propagation
        impact = compute_impact_propagation(req.inputs, inputs)
    if "i1_override" not in inputs:
        task.setdefault("ratios", [3.2, 3.5, 3.8, 4.0, 4.2, 4.5])
    try:
        json.dumps(task, allow_nan=False)
    except ValueError as exc:
        raise HTTPException(400, "任务参数包含非有限数值") from exc

    with _JOBS_LOCK:
        _load_history()
        if req.mode == "nx" and any(j["mode"] == "nx" and j["status"] == "running" for j in _JOBS.values()):
            raise HTTPException(409, "已有 NX 任务正在运行，请等待完成，或先选择计算或说明书预演")
        WORKBENCH_ROOT.mkdir(parents=True, exist_ok=True)
        root = Path(req.out_dir).resolve() if req.out_dir else WORKBENCH_ROOT / job_id
        # Never let the CLI's clean rebuild delete a previous case or user directory.
        if root.exists() and any(root.iterdir()):
            root = root / job_id
        root.mkdir(parents=True, exist_ok=True)
        task_json = root / f"{case_id}_task.json"
        _save_json(task_json, task)
        job = dict(job_id=job_id, case_id=case_id, mode=req.mode, out_root=str(root),
                   case_dir=str(root / case_id), task_json=str(task_json), inputs=inputs,
                   limits=limits, task=task, status="running", stage_idx=0, stages=STAGES,
                   started_at=time.time(), elapsed_seconds=0.0, log_path=str(root / "workbench_job.log"),
                   max_rework_rounds=max(1, min(5, req.max_rework_rounds)), owner=_OWNER,
                   impact_propagation=impact, returncode=None, summary={})
        _persist(job)
        _JOBS[job_id] = job
        try:
            threading.Thread(target=_run_job, args=(job,), daemon=True).start()
        except RuntimeError as exc:
            job.update(status="failed", error=str(exc))
            _persist(job)
            raise HTTPException(500, "无法启动生成线程") from exc
        return dict(job)


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_p = STATIC_DIR / "index.html"
    return HTMLResponse(html_p.read_text(encoding="utf-8"))


@app.get("/api/env")
def get_env() -> dict[str, Any]:
    return _detect_env()


@app.post("/api/intake")
async def api_intake(file: UploadFile = File(...)) -> dict[str, Any]:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^\w.\u4e00-\u9fff-]+", "_", Path(file.filename or "task.md").name)
    dst = UPLOADS_DIR / f"{uuid.uuid4().hex[:8]}_{safe_name}"
    dst.write_bytes(await file.read())
    try:
        res = intake_task(dst)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"任务书解析失败: {exc}") from exc
    res["uploaded_path"] = str(dst)
    res["filename"] = file.filename
    return res


@app.post("/api/generate")
def api_generate(req: GenerateRequest) -> dict[str, Any]:
    rec = _start_job(req)
    return {"job_id": rec["job_id"], "case_id": rec["case_id"], "status": rec["status"]}


@app.get("/api/jobs")
def api_list_jobs() -> list[dict[str, Any]]:
    with _JOBS_LOCK:
        _load_history()
        return [
            {
                "job_id": j["job_id"],
                "case_id": j["case_id"],
                "mode": j["mode"],
                "status": j["status"],
                "elapsed_seconds": j["elapsed_seconds"],
                "score": (j.get("summary") or {}).get("audit", {}).get("total_score"),
            }
            for j in sorted(_JOBS.values(), key=lambda j: j["started_at"], reverse=True)
        ]


@app.get("/api/jobs/{job_id}")
def api_get_job(job_id: str) -> dict[str, Any]:
    snap = _get_job(job_id)
    log_p = Path(snap["log_path"])
    snap["log_tail"] = log_p.read_text(encoding="utf-8", errors="replace")[-6000:] if log_p.is_file() else ""
    return snap


def _case_directory(job):
    root = Path(job["out_root"]).resolve()
    case = Path(job["case_dir"]).resolve()
    if case.parent != root or case.name != job["case_id"]:
        raise HTTPException(404, "任务目录无效")
    return case


@app.get("/api/jobs/{job_id}/file/{rel_path:path}")
def api_get_job_file(job_id: str, rel_path: str) -> FileResponse:
    job = _get_job(job_id)
    case_dir = _case_directory(job)
    target = (case_dir / rel_path).resolve()
    if not target.is_relative_to(case_dir) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target)


@app.get("/api/jobs/{job_id}/zip")
def api_download_zip(job_id: str) -> StreamingResponse:
    job = _get_job(job_id)
    case_dir = _case_directory(job)
    case_id = job["case_id"]
    if not case_dir.is_dir():
        raise HTTPException(status_code=404, detail="Case directory missing")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(case_dir.rglob("*")):
            if not p.is_file() or not p.resolve().is_relative_to(case_dir):
                continue
            rel = p.relative_to(case_dir).as_posix()
            if "_work_5c/" in rel or "_tmp/" in rel or rel.startswith("."):
                continue
            zf.write(p, arcname=f"{case_id}/{rel}")
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(case_id)}_deliverables.zip"},
    )


@app.post("/api/jobs/{job_id}/open-folder")
def api_open_folder(job_id: str) -> JSONResponse:
    job = _get_job(job_id)
    case_dir = _case_directory(job)
    if not case_dir.is_dir():
        raise HTTPException(status_code=404, detail="Case directory not created yet")
    if hasattr(os, "startfile"):
        os.startfile(str(case_dir))  # type: ignore[attr-defined]
    return JSONResponse({"opened": str(case_dir)})


class QuickCheckRequest(BaseModel):
    text: str
    check_type: str = "auto"


_PRESETS: list[dict[str, Any]] = [
    {
        "id": "direct_helical",
        "label": "示例 1：斜齿直联",
        "summary": "两级展开式斜齿圆柱齿轮减速器，联轴器直联，常规两班制。",
        "case_id": "SAMPLE_DIRECT_HELICAL",
        "inputs": {
            "belt_force_N": 2350,
            "belt_speed_ms": 1.32,
            "drum_diameter_mm": 310,
            "service_life_h": 28800,
            "gear_type": "helical",
            "helix_angle_deg": 12,
            "front_drive": "direct",
            "pinion_material": "40Cr_调质",
            "gear_material": "45钢_正火",
            "shaft_material": "40Cr_调质",
            "shaft_system": "integral",
            "backlash_mm": 0.1,
        },
        "limits": {"speed_error_pct": 5.0},
    },
    {
        "id": "vbelt_spur",
        "label": "示例 2：前置V带直齿",
        "summary": "前置 V 带（i_v=2.3, KA=1.1）+ 两级展开式直齿圆柱齿轮减速器。",
        "case_id": "SAMPLE_VBELT_SPUR",
        "inputs": {
            "belt_force_N": 1680,
            "belt_speed_ms": 1.1,
            "drum_diameter_mm": 252,
            "service_life_h": 20000,
            "gear_type": "spur",
            "helix_angle_deg": 0,
            "front_drive": "vbelt",
            "i_vbelt": 2.3,
            "vbelt_KA": 1.1,
            "pinion_material": "40Cr_调质",
            "gear_material": "45钢_正火",
            "shaft_material": "40Cr_调质",
            "shaft_system": "integral",
            "backlash_mm": 0.1,
        },
        "limits": {"speed_error_pct": 5.0},
    },
    {
        "id": "vbelt_helical_heavy",
        "label": "示例 3：重载斜齿V带",
        "summary": "重载带式输送机，前置 V 带 + 渗碳淬火/调质斜齿组合。",
        "case_id": "SAMPLE_VBELT_HELICAL_HEAVY",
        "inputs": {
            "belt_force_N": 3200,
            "belt_speed_ms": 1.5,
            "drum_diameter_mm": 350,
            "service_life_h": 30000,
            "gear_type": "helical",
            "helix_angle_deg": 14,
            "front_drive": "vbelt",
            "i_vbelt": 2.2,
            "vbelt_KA": 1.2,
            "pinion_material": "20CrMnTi_渗碳淬火",
            "gear_material": "40Cr_调质",
            "shaft_material": "20CrMnTi_渗碳淬火",
            "shaft_system": "integral",
            "backlash_mm": 0.1,
        },
        "limits": {"speed_error_pct": 5.0},
    },
]

_SPLIT_POWER_PROMPT = """你现在是一名资深机械工程师、NX 12 自动化专家与国标工程图审查官。
请严格加载并使用我本地安装的 3 套 v1.1 Skill：
- mechanical-design（含 references/split_power_and_tolerance_chains.md 与 sources.md）
- mechanical-drafting-expert（含 48 条国标规则与 2020–2025 版次对照表）
- mechanical-design-auditor（含 references/adversarial_review_checklist.md）

任务要求：
1. 设计类型：【分流式 / 展开式 / 同轴式】二级圆柱齿轮减速器
2. 原始参数：F = ___ N，v = ___ m/s，D = ___ mm，寿命 Lh = ___ h，工作制与载荷特性 = ___
3. 强制工程门禁：
   - 分流式高速级必须采用左右相反旋向对称斜齿抵消轴向力，NU 浮动均载支承须区分自由浮动与 0/100% 止动包络工况，并校验满载/空载/轻载最小径向载荷 Fr,min；
   - 严禁轴向公差链关键段沿用 GB/T 1804-m，按真实贴合端面建链并给出套筒/止口实测配磨公式与 Φd H7/g6 配合；
   - 除油温限值外，按 Walther 双对数法复核低速重载轴承黏度比 κ=ν/ν1=1 临界温度；
   - NX 12 导入含周期面螺纹紧固件前先切分闭合周期面，断言转换日志零片体与隔离重开零干涉；
   - 工程图输出原生 .dwg + 矢量 .pdf + 高清局部裁切 .png，使用 GB/T 5783-2025「全螺纹六角头螺栓」、GB/T 5014-2017、GB/T 10095.1-2022 等现行国标；
   - 严格遵守证据边界诚实原则，交付 Word/PDF（零空白页、目录页码准确）及全量 SHA-256 清单。"""


def _parse_checklist_md(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    domains: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    idx = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("## "):
            cur = {"domain": line[3:].strip(), "items": []}
            domains.append(cur)
        elif cur is not None and line.startswith("- [ ] "):
            idx += 1
            cur["items"].append({"id": f"chk_{idx:02d}", "text": line[6:].strip()})
    return [d for d in domains if d["items"]]


def _parse_gb_table_md(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    rows: list[dict[str, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line.startswith("|") or line.startswith("|---") or "标准领域" in line:
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if len(cols) >= 4:
            rows.append({
                "domain": cols[0].replace("**", ""),
                "old_code": cols[1].replace("`", ""),
                "active_code": cols[2].replace("**", "").replace("`", ""),
                "notes": cols[3],
            })
    return rows


@app.get("/api/presets")
def api_presets() -> list[dict[str, Any]]:
    return _PRESETS


@app.get("/api/v11/knowledge")
def api_v11_knowledge() -> dict[str, Any]:
    checklist_p = REPO_ROOT / "skills" / "mechanical-design-auditor" / "references" / "adversarial_review_checklist.md"
    gb_p = REPO_ROOT / "skills" / "mechanical-drafting-expert" / "references" / "09_gb_standards_reconciliation.md"
    rules_p = REPO_ROOT / "skills" / "mechanical-drafting-expert" / "rules" / "drafting_rules.json"
    rules_meta = {"version": "1.1.0", "rule_count": 0, "domain_counts": {}}
    if rules_p.is_file():
        rdoc = json.loads(rules_p.read_text(encoding="utf-8"))
        dcounts: dict[str, int] = {}
        for r in rdoc.get("rules", []):
            dom = str(r.get("domain", "other"))
            dcounts[dom] = dcounts.get(dom, 0) + 1
        rules_meta = {
            "version": rdoc.get("version", "1.1.0"),
            "rule_count": len(rdoc.get("rules", [])),
            "domain_counts": dcounts,
        }
    return {
        "version": "1.1.0",
        "rules": rules_meta,
        "checklist_domains": _parse_checklist_md(checklist_p),
        "gb_standards": _parse_gb_table_md(gb_p),
        "skills": [
            {
                "name": "mechanical-design",
                "version": "v1.1",
                "summary": "涵盖常规展开式全自动计算与建模流水线，以及分流式双路斜齿、NU 轻载防打滑、轴向公差链配磨、Walther 黏度比耦合与 NX 12 零片体规范。",
            },
            {
                "name": "mechanical-drafting-expert",
                "version": "v1.1",
                "summary": f"内置 {rules_meta['rule_count']} 条带教材页码来源的可执行制图规则、2020–2025 现行国标纠偏、原生堆叠偏差与装配图 4 类必标尺寸规范。",
            },
            {
                "name": "mechanical-design-auditor",
                "version": "v1.1",
                "summary": "完全独立于生产代码的 10 域工程验收器 + 8 域制图验收器 + 7 大维度红队对抗自查清单（关键错一票否决）。",
            },
        ],
        "split_power_prompt": _SPLIT_POWER_PROMPT,
    }


@app.post("/api/v11/quick-check")
def api_v11_quick_check(req: QuickCheckRequest) -> dict[str, Any]:
    rules_dir = REPO_ROOT / "skills" / "mechanical-drafting-expert" / "rules"
    if str(rules_dir) not in sys.path:
        sys.path.insert(0, str(rules_dir))
    from rule_evaluator import (  # noqa: E402
        check_active_gb_standards,
        check_bolt_bom_naming,
        check_general_roughness_note,
        check_stacked_deviation_syntax,
    )

    text = req.text or ""
    lines = text.splitlines()
    issues: list[dict[str, str]] = []
    checked = [
        "废止国标版次检测 (GB/T 1182/1800/3077/5014/5783/13575.1/283/13871.1)",
        "GB/T 5783 全螺纹六角头螺栓命名检测",
        "滚动轴承装配图双边配合禁令检测",
        "未注表面粗糙度空符号检测",
        "原生 MTEXT 堆叠极限偏差语法检测",
    ]

    for pat in check_active_gb_standards(text):
        m = re.search(pat, text)
        hit = m.group(0) if m else pat
        issues.append({
            "severity": "error",
            "rule": "GB-EDITION",
            "message": f"检测到已废止或旧版国标编号：{hit}",
            "suggestion": "请核对 2020–2025 现行有效国标对照表并更新标准版次。",
        })

    for i, ln in enumerate(lines, 1):
        if re.search(r"GB/T\s*5783", ln, re.IGNORECASE) and not check_bolt_bom_naming("GB/T 5783", ln):
            issues.append({
                "severity": "error",
                "rule": "GB5783-NAME",
                "message": f"第 {i} 行将 GB/T 5783 螺栓误写为“螺钉”：{ln.strip()[:80]}",
                "suggestion": "请改为规范名称「全螺纹六角头螺栓」。",
            })
        if "轴承" in ln and re.search(r"H\d+/[a-zA-Z]{1,2}\d+", ln):
            issues.append({
                "severity": "error",
                "rule": "BEARING-FIT",
                "message": f"第 {i} 行疑似给滚动轴承标注了双边配合代号：{ln.strip()[:80]}",
                "suggestion": "滚动轴承为标准组件，装配图内圈仅标轴颈公差带（如 k6），外圈仅标座孔公差带（如 H7）。",
            })
        if ("√(√)" in ln) or ("其余" in ln and not check_general_roughness_note(ln)):
            issues.append({
                "severity": "warning",
                "rule": "ROUGHNESS-NOTE",
                "message": f"第 {i} 行表面粗糙度总注缺少明确 Ra 数值：{ln.strip()[:80]}",
                "suggestion": "请改为带数值的规范标注，例如「其余 Ra 12.5 (√)」。",
            })
        if (r"\S" in ln or "＾" in ln) and not check_stacked_deviation_syntax(ln):
            issues.append({
                "severity": "error",
                "rule": "MTEXT-STACK",
                "message": f"第 {i} 行 MTEXT 堆叠极限偏差语法异常或含全角符号：{ln.strip()[:80]}",
                "suggestion": r"请使用原生 ASCII 堆叠语法，例如 58{\H0.72x;\S0^ -0.2;}。",
            })

    return {
        "passed": len(issues) == 0,
        "issue_count": len(issues),
        "issues": issues,
        "checked_rules": checked,
    }


@app.post("/api/jobs/{job_id}/mutate")
def api_mutate_job(job_id: str, mut: MutateRequest) -> dict[str, Any]:
    job = _get_job(job_id)
    mode = mut.mode if mut.mode is not None else job["mode"]
    delta = mut.model_dump(exclude={"mode"}, exclude_none=True)
    if not delta and mode == job["mode"]:
        raise HTTPException(400, "请至少修改一项参数或切换生成模式")
    if "vbelt_KA" in delta and job["inputs"].get("front_drive") != "vbelt":
        raise HTTPException(400, "直联任务不适用 V 带工况系数")
    req = GenerateRequest(**{**job["task"], "case_id": job["case_id"] + "_MUT",
                             "mode": mode, "mutation": {"inputs": delta},
                             "max_rework_rounds": job["max_rework_rounds"]})
    return api_generate(req)
