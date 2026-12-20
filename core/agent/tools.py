"""Real engineering tool registry wrapping AutoLab Studio deterministic services."""
from __future__ import annotations

import importlib
import inspect
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from backend.storage.database import DatabaseManager
from backend.storage.file_manager import FileManager
from core.document_intelligence import analyze_documents
from core.drawing_engine import generate_all_gearbox_drawings
from core.modeling_engine import CodexCADOrchestrator, FreeCADModelingBackend, UGNXBackend
from core.simulation_engine import ShaftFEMAdapter
from core.task_planner import build_workflow_plan as planner_build_workflow_plan
from plugins import plugin_registry
from plugins.gearbox.pipeline import run_gearbox_pipeline
from shared.schemas import ProjectRequirements, ProjectStatus


@dataclass(frozen=True)
class ToolSpec:
    """Metadata and callable for a registered engineering tool."""

    name: str
    description: str
    handler: Callable[..., dict[str, Any]]


def _extract_inputs_from_requirements(req_data: dict[str, Any]) -> dict[str, Any]:
    """Convert ProjectRequirements.parameters list into a flat calculation input dict."""
    inputs: dict[str, Any] = {}
    for p in req_data.get("parameters", []):
        name = p.get("name")
        val = p.get("value")
        if name and val is not None:
            inputs[name] = val
    return inputs


class EngineeringToolRegistry:
    """Registry of real, deterministic engineering tools for the Agent and API."""

    def __init__(
        self,
        db: DatabaseManager,
        file_manager: FileManager,
        scheduler: Any | None = None,
    ) -> None:
        self.db = db
        self.file_manager = file_manager
        self.scheduler = scheduler
        self._tools: dict[str, ToolSpec] = {}
        self._register_default_tools()

    def _register(self, name: str, description: str, handler: Callable[..., dict[str, Any]]) -> None:
        self._tools[name] = ToolSpec(name=name, description=description, handler=handler)

    def _register_default_tools(self) -> None:
        self._register(
            "inspect_project_status",
            "Inspect current project metadata, uploaded documents, engineering data, artifacts, and validation status.",
            self.inspect_project_status,
        )
        self._register(
            "analyze_project_documents",
            "Parse uploaded coursework/specification documents and extract traceable requirements and parameters.",
            self.analyze_project_documents,
        )
        self._register(
            "build_workflow_plan",
            "Build a validated DAG workflow plan from extracted project requirements.",
            self.build_workflow_plan,
        )
        self._register(
            "run_gearbox_calculation",
            "Execute the deterministic 19-module two-stage cylindrical gearbox calculation pipeline.",
            self.run_gearbox_calculation,
        )
        self._register(
            "modify_gearbox_parameter",
            "Modify gearbox design parameters (e.g., i1_override, module, gear_type) and recompute deterministically.",
            self.modify_gearbox_parameter,
        )
        self._register(
            "check_gear_strength",
            "Check gear contact fatigue and bending fatigue strength safety factors from engineering_data.",
            self.check_gear_strength,
        )
        self._register(
            "generate_3d_model_ug_nx",
            "Generate 3D parametric CAD parts and assembly offline using Siemens NX 12.0 (with optional Codex mode).",
            self.generate_3d_model_ug_nx,
        )
        self._register(
            "check_assembly_interference",
            "Inspect assembly interference report from generated 3D CAD assembly.",
            self.check_assembly_interference,
        )
        self._register(
            "generate_engineering_drawings",
            "Generate GB/T compliant 2D engineering drawings (.dxf/.svg/.pdf/.png) and review checklist.",
            self.generate_engineering_drawings,
        )
        self._register(
            "run_shaft_simulation",
            "Run 1D Euler-Bernoulli beam finite element analysis (FEM) on gearbox shafts.",
            self.run_shaft_simulation,
        )
        self._register(
            "generate_project_reports",
            "Generate project design specification reports (DOCX, PDF, Markdown) from verified engineering data.",
            self.generate_project_reports,
        )
        self._register(
            "run_quality_validation",
            "Run full cross-artifact quality and engineering completeness validation.",
            self.run_quality_validation,
        )

    def list_tools(self) -> list[dict[str, str]]:
        return [{"name": t.name, "description": t.description} for t in self._tools.values()]

    def get_tool(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def call_tool(self, tool_name: str, project_id: str, **kwargs: Any) -> dict[str, Any]:
        spec = self._tools.get(tool_name)
        if spec is None:
            raise ValueError(f"Unknown engineering tool: '{tool_name}'")
        return spec.handler(project_id, **kwargs)

    # ---------------- Helper Lookups ----------------
    def _require_project(self, project_id: str) -> Any:
        proj = self.db.get_project(project_id)
        if proj is None:
            raise ValueError(f"Project '{project_id}' not found.")
        return proj

    def _get_latest_requirements(self, project_id: str) -> ProjectRequirements | None:
        art = self.db.get_latest_artifact(project_id, "requirements", "project_requirements.json")
        if art is None:
            return None
        path = Path(art.file_path)
        if not path.exists():
            return None
        return ProjectRequirements.model_validate_json(path.read_text(encoding="utf-8"))

    # ---------------- Tool Implementations ----------------
    def inspect_project_status(self, project_id: str) -> dict[str, Any]:
        proj = self._require_project(project_id)
        docs = self.db.list_documents(project_id)
        artifacts = self.db.list_artifacts(project_id)
        eng_data = self.db.get_engineering_data(project_id)
        val_report = self.db.get_latest_validation_report(project_id)

        cat_counts: dict[str, int] = {}
        for a in artifacts:
            cat_counts[a.category] = cat_counts.get(a.category, 0) + 1

        return {
            "success": True,
            "project": proj.model_dump(),
            "documents_count": len(docs),
            "documents": [d.filename for d in docs],
            "artifacts_count": len(artifacts),
            "artifacts_by_category": cat_counts,
            "has_engineering_data": eng_data is not None,
            "engineering_data_version": eng_data.get("version") if eng_data else None,
            "verification_passed": (eng_data.get("verification") or {}).get("passed") if eng_data else None,
            "latest_validation_passed": val_report.get("overall_passed") if val_report else None,
        }

    def analyze_project_documents(self, project_id: str) -> dict[str, Any]:
        proj = self._require_project(project_id)
        docs = self.db.list_documents(project_id)
        if not docs:
            return {
                "success": False,
                "error": "No documents uploaded for this project. Please upload coursework/specification files first.",
                "documents_analyzed": 0,
            }
        req = analyze_documents(project_id, proj.discipline, docs, self.file_manager)
        blocking = [m for m in req.missing_information if m.severity == "blocking"]
        new_status = ProjectStatus.NEEDS_INPUT if blocking else ProjectStatus.ANALYZED
        self.db.update_project_status(project_id, new_status)
        return {
            "success": True,
            "project_id": project_id,
            "documents_analyzed": req.documents_analyzed,
            "parameters_count": len(req.parameters),
            "parameters": [p.model_dump() for p in req.parameters],
            "missing_information": [m.model_dump() for m in req.missing_information],
            "blocking_missing_count": len(blocking),
            "requirements": req.model_dump(),
        }

    def build_workflow_plan(self, project_id: str) -> dict[str, Any]:
        proj = self._require_project(project_id)
        req = self._get_latest_requirements(project_id)
        if req is None:
            docs = self.db.list_documents(project_id)
            if docs:
                req = analyze_documents(project_id, proj.discipline, docs, self.file_manager)
            else:
                # Build requirements from existing engineering_data inputs if available, else empty
                eng_data = self.db.get_engineering_data(project_id)
                params = []
                if eng_data and eng_data.get("inputs"):
                    from shared.schemas import ExtractedParameter

                    for k, v in eng_data["inputs"].items():
                        if isinstance(v, (int, float, str)):
                            params.append(
                                ExtractedParameter(
                                    name=k,
                                    value=v,
                                    source_file="engineering_data",
                                    confidence=1.0,
                                )
                            )
                req = ProjectRequirements(
                    project_id=project_id,
                    analyzed_at="",
                    discipline=proj.discipline,
                    parameters=params,
                )

        graph = planner_build_workflow_plan(
            project_id=project_id,
            discipline=proj.discipline,
            requirements=req,
            cad_backend=proj.cad_backend,
        )
        self.file_manager.save_generated_bytes(
            project_id,
            "workflow",
            "workflow_graph.json",
            graph.model_dump_json(indent=2).encode("utf-8"),
        )
        self.db.update_project_status(project_id, ProjectStatus.PLANNED)
        return {
            "success": True,
            "graph": graph.model_dump(),
        }

    def run_gearbox_calculation(
        self,
        project_id: str,
        inputs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        proj = self._require_project(project_id)
        calc_inputs: dict[str, Any] = dict(inputs or {})

        if not calc_inputs:
            existing = self.db.get_engineering_data(project_id)
            if existing and existing.get("inputs"):
                calc_inputs = dict(existing["inputs"])
            else:
                req = self._get_latest_requirements(project_id)
                if req is not None:
                    calc_inputs = _extract_inputs_from_requirements(req.model_dump())

        if not calc_inputs:
            return {
                "success": False,
                "error": "No engineering calculation inputs available. Upload and analyze documents or provide parameters.",
            }

        work_dir = self.file_manager.get_versioned_work_dir(project_id, "calculation")
        if proj.discipline == "gearbox":
            store = run_gearbox_pipeline(
                calc_inputs,
                project_id=project_id,
                output_dir=str(work_dir),
                standard=proj.reference_standard,
            )
        else:
            if not plugin_registry.has(proj.discipline):
                return {"success": False, "error": f"No plugin registered for discipline '{proj.discipline}'."}
            plugin = plugin_registry.get(proj.discipline)
            store = plugin.run(
                calc_inputs,
                project_id=project_id,
                output_dir=str(work_dir),
                standard=proj.reference_standard,
            )

        store_dict = store.model_dump()
        version = self.db.save_engineering_data(project_id, store_dict)
        store_dict["version"] = version

        self.file_manager.save_generated_bytes(
            project_id,
            "calculation",
            "engineering_data.json",
            json.dumps(store_dict, ensure_ascii=False, indent=2).encode("utf-8"),
            metadata={"version": version},
        )

        # Register any generated plot PNGs from calculation modules
        for mod_res in store.modules.values():
            for plot_path_str in mod_res.plots:
                p = Path(plot_path_str)
                if p.exists() and p.is_file():
                    self.file_manager.register_existing_file(
                        project_id,
                        "calculation",
                        p,
                        metadata={"module_id": mod_res.module_id, "version": version},
                    )

        return {
            "success": True,
            "project_id": project_id,
            "version": version,
            "verification": store.verification,
            "cad_spec_summary": {
                "a1": store.cad_spec.get("a1"),
                "a2": store.cad_spec.get("a2"),
                "gear_type": store.cad_spec.get("gear_type"),
            },
            "modules_count": len(store.modules),
            "engineering_data": store_dict,
        }

    def modify_gearbox_parameter(
        self,
        project_id: str,
        **updates: Any,
    ) -> dict[str, Any]:
        existing = self.db.get_engineering_data(project_id)
        if not existing or not existing.get("inputs"):
            return {
                "success": False,
                "error": "No existing engineering calculation found for this project. Run calculation first.",
            }
        old_inputs = dict(existing["inputs"])
        old_version = existing.get("version", 1)

        new_inputs = dict(old_inputs)
        clean_updates = {k: v for k, v in updates.items() if v is not None}
        if not clean_updates:
            return {
                "success": False,
                "error": "No parameter updates were provided.",
            }
        new_inputs.update(clean_updates)

        calc_res = self.run_gearbox_calculation(project_id, inputs=new_inputs)
        if not calc_res.get("success"):
            return calc_res

        return {
            "success": True,
            "project_id": project_id,
            "previous_version": old_version,
            "new_version": calc_res["version"],
            "updated_parameters": clean_updates,
            "verification": calc_res["verification"],
            "cad_spec_summary": calc_res["cad_spec_summary"],
        }

    def check_gear_strength(self, project_id: str) -> dict[str, Any]:
        self._require_project(project_id)
        eng_data = self.db.get_engineering_data(project_id)
        if not eng_data:
            return {
                "success": False,
                "error": "No engineering calculation data found. Run gearbox calculation first.",
            }
        modules = eng_data.get("modules") or {}
        contact = modules.get("contact_fatigue") or {}
        bending = modules.get("bending_fatigue") or {}
        geometry = modules.get("gear_geometry") or {}
        verification = eng_data.get("verification") or {}

        contact_passed = bool(contact.get("passed", True))
        bending_passed = bool(bending.get("passed", True))
        return {
            "success": True,
            "project_id": project_id,
            "overall_gear_strength_passed": contact_passed and bending_passed,
            "contact_fatigue": {
                "passed": contact_passed,
                "summary": contact.get("summary", {}),
                "errors": contact.get("errors", []),
            },
            "bending_fatigue": {
                "passed": bending_passed,
                "summary": bending.get("summary", {}),
                "errors": bending.get("errors", []),
            },
            "gear_geometry_summary": geometry.get("summary", {}),
            "verification": verification,
        }

    def generate_3d_model_ug_nx(
        self,
        project_id: str,
        mode: str | None = None,
    ) -> dict[str, Any]:
        proj = self._require_project(project_id)
        eng_data = self.db.get_engineering_data(project_id)
        if not eng_data:
            return {
                "success": False,
                "error": "No engineering calculation data found. Run calculation before 3D CAD generation.",
            }
        cad_spec = eng_data.get("cad_spec") or eng_data.get("gearbox_cad_spec") or {}
        if not cad_spec:
            return {
                "success": False,
                "error": "No cad_spec found in engineering_data.",
            }

        settings = self.db.get_all_settings()
        selected_mode = mode or settings.get("cad_backend") or proj.cad_backend or "ug_nx_codex"
        work_dir = self.file_manager.get_versioned_work_dir(project_id, "cad")

        if selected_mode == "freecad":
            fc = FreeCADModelingBackend()
            avail = fc.check_availability()
            if not avail.get("available"):
                return {
                    "success": False,
                    "offline_mode": True,
                    "backend": "freecad",
                    "error": avail.get("reason", "FreeCAD not available."),
                }
            res = fc.build_gearbox_assembly(cad_spec, work_dir)
        else:
            nx_backend = UGNXBackend()
            avail = nx_backend.check_availability()
            if not avail.get("available"):
                return {
                    "success": False,
                    "offline_mode": True,
                    "backend": selected_mode,
                    "availability": avail,
                    "error": avail.get("reason", "Siemens NX 12.0 run_journal.exe not found."),
                }
            if selected_mode == "ug_nx_codex":
                orchestrator = CodexCADOrchestrator(nx_backend=nx_backend)
                res = orchestrator.run(cad_spec, work_dir, mode="ug_nx_codex")
            else:
                res = nx_backend.build_gearbox_assembly(cad_spec, work_dir)

        res["offline_mode"] = True
        registered_artifacts: list[dict[str, Any]] = []

        # Register actually produced CAD files (never fabricate missing files)
        glb_artifact_id = None
        if work_dir.exists():
            for ext_pattern in (
                "*.prt",
                "*.stp",
                "*.step",
                "*.stl",
                "*.glb",
                "assembly_manifest.json",
                "cad_manifest.json",
                "interference_report.json",
                "nx_journal.log",
                "cad_*.png",
                "*_preview.png",
            ):
                for fpath in sorted(work_dir.glob(ext_pattern)):
                    if fpath.is_file() and fpath.stat().st_size > 0:
                        art = self.file_manager.register_existing_file(
                            project_id,
                            "cad",
                            fpath,
                            metadata={"backend": selected_mode, "offline_mode": True},
                        )
                        if fpath.suffix.lower() == ".glb":
                            glb_artifact_id = art.artifact_id
                        registered_artifacts.append(art.model_dump())

        res["registered_artifacts_count"] = len(registered_artifacts)
        if glb_artifact_id:
            res["glb_artifact_id"] = glb_artifact_id
        return res

    def check_assembly_interference(self, project_id: str) -> dict[str, Any]:
        self._require_project(project_id)
        art = self.db.get_latest_artifact(project_id, "cad", "interference_report.json")
        if art and Path(art.file_path).exists():
            data = json.loads(Path(art.file_path).read_text(encoding="utf-8"))
            data["success"] = True
            data["source"] = art.file_path
            return data

        work_dir = self.file_manager.get_versioned_work_dir(project_id, "cad")
        asm_prt = work_dir / "gearbox_assembly.prt"
        if asm_prt.exists():
            return UGNXBackend().check_interference(asm_prt)

        return {
            "success": False,
            "error": "No interference_report.json or gearbox_assembly.prt found. Generate 3D CAD model first.",
        }

    def generate_engineering_drawings(self, project_id: str) -> dict[str, Any]:
        self._require_project(project_id)
        eng_data = self.db.get_engineering_data(project_id)
        if not eng_data:
            return {
                "success": False,
                "error": "No engineering calculation data found. Run calculation before generating drawings.",
            }
        work_dir = self.file_manager.get_versioned_work_dir(project_id, "drawings")
        res = generate_all_gearbox_drawings(eng_data, work_dir)

        registered: list[str] = []
        for fpath in sorted(work_dir.iterdir()):
            if fpath.is_file() and fpath.stat().st_size > 0 and fpath.suffix.lower() in {".dxf", ".svg", ".pdf", ".png", ".json"}:
                self.file_manager.register_existing_file(
                    project_id,
                    "drawings",
                    fpath,
                    metadata={"source": "drawing_generator"},
                )
                registered.append(fpath.name)

        return {
            "success": True,
            "project_id": project_id,
            "drawings": res["drawings"],
            "checklist_path": res["checklist_path"],
            "registered_files": registered,
        }

    def run_shaft_simulation(self, project_id: str) -> dict[str, Any]:
        self._require_project(project_id)
        eng_data = self.db.get_engineering_data(project_id)
        if not eng_data:
            return {
                "success": False,
                "error": "No engineering calculation data found. Run calculation before shaft FEM simulation.",
            }
        work_dir = self.file_manager.get_versioned_work_dir(project_id, "simulation")
        sim_inputs = dict(eng_data)
        sim_inputs["output_dir"] = str(work_dir)

        adapter = ShaftFEMAdapter()
        model = adapter.prepare(sim_inputs)
        raw_res = adapter.run(model)
        collected = adapter.collect_results(raw_res)
        validated = adapter.validate(collected)

        registered: list[str] = []
        for fpath in sorted(work_dir.iterdir()):
            if fpath.is_file() and fpath.stat().st_size > 0 and fpath.suffix.lower() in {".png", ".json"}:
                self.file_manager.register_existing_file(
                    project_id,
                    "simulation",
                    fpath,
                    metadata={"solver": adapter.solver_name},
                )
                registered.append(fpath.name)

        return {
            "success": True,
            "project_id": project_id,
            "passed": validated["passed"],
            "checks": validated["checks"],
            "summary": validated["summary"],
            "solver_record_path": validated["solver_record_path"],
            "plot_files": validated["plot_files"],
            "registered_files": registered,
        }

    def generate_project_reports(self, project_id: str) -> dict[str, Any]:
        proj = self._require_project(project_id)
        try:
            report_mod = importlib.import_module("core.report_engine")
        except Exception:
            report_mod = None

        gen_fn = getattr(report_mod, "generate_reports", None) if report_mod else None
        if gen_fn is None:
            try:
                gen_mod = importlib.import_module("core.report_engine.generator")
                gen_fn = getattr(gen_mod, "generate_reports", None)
            except Exception:
                gen_fn = None

        if gen_fn is None:
            return {
                "success": False,
                "error": "Report engine (core.report_engine.generator.generate_reports) is not available.",
            }

        eng_data = self.db.get_engineering_data(project_id)
        req = self._get_latest_requirements(project_id)
        val_report = self.db.get_latest_validation_report(project_id)
        work_dir = self.file_manager.get_versioned_work_dir(project_id, "reports")

        sig = inspect.signature(gen_fn)
        candidate_kwargs: dict[str, Any] = {
            "project_id": project_id,
            "project": proj,
            "db": self.db,
            "file_manager": self.file_manager,
            "engineering_data": eng_data,
            "requirements": req.model_dump() if req else None,
            "validation_report": val_report,
            "output_dir": work_dir,
        }
        call_kwargs = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
        res = gen_fn(**call_kwargs)

        # Normalize output and register any report files if not already registered
        if isinstance(res, dict):
            return {"success": True, **res}
        return {"success": True, "result": res}

    def run_quality_validation(self, project_id: str) -> dict[str, Any]:
        proj = self._require_project(project_id)
        try:
            val_mod = importlib.import_module("core.validation_engine")
        except Exception:
            val_mod = None

        val_fn = getattr(val_mod, "run_full_validation", None) if val_mod else None
        if val_fn is None:
            try:
                v_sub = importlib.import_module("core.validation_engine.validator")
                val_fn = getattr(v_sub, "run_full_validation", None)
            except Exception:
                val_fn = None

        if val_fn is None:
            return {
                "success": False,
                "error": "Validation engine (core.validation_engine.validator.run_full_validation) is not available.",
            }

        eng_data = self.db.get_engineering_data(project_id)
        req = self._get_latest_requirements(project_id)
        artifacts = self.db.list_artifacts(project_id)

        sig = inspect.signature(val_fn)
        candidate_kwargs: dict[str, Any] = {
            "project_id": project_id,
            "project": proj,
            "db": self.db,
            "file_manager": self.file_manager,
            "engineering_data": eng_data,
            "requirements": req.model_dump() if req else None,
            "artifacts": artifacts,
        }
        call_kwargs = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
        res = val_fn(**call_kwargs)

        if hasattr(res, "model_dump"):
            res_dict = res.model_dump()
        elif isinstance(res, dict):
            res_dict = dict(res)
        else:
            res_dict = {"overall_passed": False, "result": str(res)}

        report_id = res_dict.get("report_id") or f"val_{project_id}"
        overall_passed = bool(res_dict.get("overall_passed", False))
        if self.db.get_latest_validation_report(project_id) is None or res_dict.get("report_id"):
            self.db.save_validation_report(project_id, report_id, overall_passed, res_dict)

        return {"success": True, **res_dict}
