"""DAG workflow planner converting ProjectRequirements into a validated TaskNode graph."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import networkx as nx

from shared.schemas import ProjectRequirements, TaskNode, TaskStatus, WorkflowGraph


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def validate_workflow_dag(tasks: list[TaskNode]) -> nx.DiGraph:
    """Build a networkx.DiGraph and verify all dependencies exist and form a DAG."""
    graph = nx.DiGraph()
    task_ids = {t.task_id for t in tasks}
    for t in tasks:
        graph.add_node(t.task_id, stage=t.stage)

    for t in tasks:
        for dep in t.dependencies:
            if dep not in task_ids:
                raise ValueError(f"Task '{t.task_id}' depends on unknown task '{dep}'.")
            graph.add_edge(dep, t.task_id)

    if not nx.is_directed_acyclic_graph(graph):
        cycles = list(nx.simple_cycles(graph))
        raise ValueError(f"Workflow graph contains cyclic dependencies: {cycles}")

    return graph


def build_workflow_plan(
    project_id: str,
    discipline: str,
    requirements: ProjectRequirements,
    cad_backend: str = "ug_nx_codex",
    version: int = 1,
) -> WorkflowGraph:
    """Convert extracted ProjectRequirements into a validated WorkflowGraph DAG."""
    blocking_missing = [m for m in requirements.missing_information if m.severity == "blocking"]
    param_map: dict[str, Any] = {p.name: p.value for p in requirements.parameters}
    base_ctx = {
        "project_id": project_id,
        "discipline": discipline,
        "cad_backend": cad_backend,
        "parameters": param_map,
    }

    tasks: list[TaskNode] = [
        TaskNode(
            task_id="doc_parse",
            task_name="Document Parsing & Extraction",
            description="Parse uploaded coursework documents and extract parameters with provenance.",
            stage="doc_parse",
            input={"documents": requirements.documents_analyzed, **base_ctx},
            output={},
            dependencies=[],
            required_tools=["doc_parse"],
            validation_rules=["requirements_json_exists"],
            status=TaskStatus.PENDING,
            retry_count=0,
            requires_approval=False,
            version=version,
        ),
        TaskNode(
            task_id="check_missing",
            task_name="Missing Parameter & Confirmation Check",
            description="Verify all required engineering parameters and flag missing or low-confidence items.",
            stage="check_missing",
            input={
                "missing_count": len(blocking_missing),
                "missing_params": [m.param_name for m in blocking_missing],
                **base_ctx,
            },
            output={},
            dependencies=["doc_parse"],
            required_tools=["check_missing"],
            validation_rules=["missing_info_checked"],
            status=TaskStatus.PENDING,
            retry_count=0,
            requires_approval=False,
            version=version,
        ),
    ]

    calc_dependency = "check_missing"
    if blocking_missing:
        tasks.append(
            TaskNode(
                task_id="missing_params_gate",
                task_name="User Confirmation Gate for Missing Parameters",
                description="Await user/teacher input for blocking missing parameters before engineering calculation.",
                stage="missing_params_gate",
                input={
                    "blocking_items": [m.model_dump() for m in blocking_missing],
                    **base_ctx,
                },
                output={},
                dependencies=["check_missing"],
                required_tools=["missing_params_gate"],
                validation_rules=["all_blocking_params_provided"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=True,
                version=version,
            )
        )
        calc_dependency = "missing_params_gate"

    tasks.extend(
        [
            TaskNode(
                task_id="calc_execute",
                task_name="Engineering Design Calculation",
                description=f"Run deterministic {discipline} engineering calculations and verify strength/life criteria.",
                stage="calc_execute",
                input=base_ctx,
                output={},
                dependencies=[calc_dependency],
                required_tools=["calc_execute"],
                validation_rules=["calculation_passed", "unit_consistency_ok"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
            TaskNode(
                task_id="cad_modeling",
                task_name="3D Parametric CAD Modeling",
                description=f"Generate 3D CAD models and assembly via {cad_backend}.",
                stage="cad_modeling",
                input=base_ctx,
                output={},
                dependencies=["calc_execute"],
                required_tools=["cad_modeling"],
                validation_rules=["step_and_cad_files_generated"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
            TaskNode(
                task_id="eng_drawing",
                task_name="2D Engineering Drawing Generation",
                description="Generate 2D assembly and detail drawings (DXF/PDF) with tolerances and title block.",
                stage="eng_drawing",
                input=base_ctx,
                output={},
                dependencies=["calc_execute"],
                required_tools=["eng_drawing"],
                validation_rules=["drawing_views_and_dimensions_ok"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
            TaskNode(
                task_id="fem_simulation",
                task_name="Structural FEM Simulation",
                description="Run finite element stress/deflection verification on critical components.",
                stage="fem_simulation",
                input=base_ctx,
                output={},
                dependencies=["calc_execute"],
                required_tools=["fem_simulation"],
                validation_rules=["fem_convergence_and_safety_factor_ok"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
            TaskNode(
                task_id="report_generate",
                task_name="Design Specification & Report Generation",
                description="Compile calculation book, plots, CAD/FEM summaries into DOCX/PDF/Markdown report.",
                stage="report_generate",
                input=base_ctx,
                output={},
                dependencies=["cad_modeling", "eng_drawing", "fem_simulation"],
                required_tools=["report_generate"],
                validation_rules=["report_artifacts_generated"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
            TaskNode(
                task_id="qa_validate",
                task_name="Engineering QA & Cross-Artifact Validation",
                description="Validate cross-artifact consistency, units, geometry, and deliverables completeness.",
                stage="qa_validate",
                input=base_ctx,
                output={},
                dependencies=["report_generate"],
                required_tools=["qa_validate"],
                validation_rules=["overall_validation_passed"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
            TaskNode(
                task_id="package_deliverables",
                task_name="Package Final Deliverables",
                description="Bundle all verified artifacts into the final deliverable package.",
                stage="package_deliverables",
                input=base_ctx,
                output={},
                dependencies=["qa_validate"],
                required_tools=["package_deliverables"],
                validation_rules=["package_manifest_complete"],
                status=TaskStatus.PENDING,
                retry_count=0,
                requires_approval=False,
                version=version,
            ),
        ]
    )

    validate_workflow_dag(tasks)

    return WorkflowGraph(
        project_id=project_id,
        graph_id=f"graph_{uuid.uuid4().hex[:10]}",
        version=version,
        created_at=_now(),
        tasks=tasks,
    )
