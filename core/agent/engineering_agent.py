"""Deterministic bilingual (ZH/EN) Engineering Agent with real tool execution."""
from __future__ import annotations

import re
from typing import Any

from backend.storage.database import DatabaseManager
from backend.storage.file_manager import FileManager
from core.agent.tools import EngineeringToolRegistry


class EngineeringAgent:
    """Offline deterministic engineering agent routing natural language to verified tools."""

    def __init__(
        self,
        db: DatabaseManager,
        file_manager: FileManager,
        registry: EngineeringToolRegistry | None = None,
    ) -> None:
        self.db = db
        self.file_manager = file_manager
        self.registry = registry or EngineeringToolRegistry(db, file_manager)

    # ---------------- Parameter Extraction ----------------
    @staticmethod
    def _extract_parameter_updates(message: str) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        # High-speed stage ratio i1
        m_i1 = re.search(
            r"(?:高速级传动比|第一级传动比|i1_override|i1|high[-_\s]*speed\s*ratio)[^0-9]*?(\d+(?:\.\d+)?)",
            message,
            re.IGNORECASE,
        )
        if m_i1:
            updates["i1_override"] = float(m_i1.group(1))

        # Module m
        m_mod = re.search(
            r"(?:模数|module)[^0-9]*?(\d+(?:\.\d+)?)",
            message,
            re.IGNORECASE,
        )
        if m_mod:
            updates["module"] = float(m_mod.group(1))

        # Helix angle
        m_beta = re.search(
            r"(?:螺旋角|helix\s*angle)[^0-9]*?(\d+(?:\.\d+)?)",
            message,
            re.IGNORECASE,
        )
        if m_beta:
            updates["helix_angle_deg"] = float(m_beta.group(1))

        # Gear type
        if any(k in message.lower() for k in ("直齿", "spur")):
            updates["gear_type"] = "spur"
        elif any(k in message.lower() for k in ("斜齿", "helical")):
            updates["gear_type"] = "helical"

        # Belt force / speed / drum diameter / service life
        m_f = re.search(r"(?:拉力|belt_force_N)[^0-9]*?(\d+(?:\.\d+)?)", message, re.IGNORECASE)
        if m_f:
            updates["belt_force_N"] = float(m_f.group(1))

        m_v = re.search(r"(?:带速|belt_speed_ms)[^0-9]*?(\d+(?:\.\d+)?)", message, re.IGNORECASE)
        if m_v:
            updates["belt_speed_ms"] = float(m_v.group(1))

        m_d = re.search(r"(?:滚筒直径|drum_diameter_mm)[^0-9]*?(\d+(?:\.\d+)?)", message, re.IGNORECASE)
        if m_d:
            updates["drum_diameter_mm"] = float(m_d.group(1))

        m_life = re.search(r"(?:寿命|service_life_h)[^0-9]*?(\d+(?:\.\d+)?)", message, re.IGNORECASE)
        if m_life:
            updates["service_life_h"] = float(m_life.group(1))

        return updates

    # ---------------- Intent Routing ----------------
    def _route_intent(self, message: str) -> tuple[str, dict[str, Any]]:
        msg = message.strip()
        lower = msg.lower()

        # 1. Full end-to-end auto design
        if any(
            k in lower
            for k in (
                "自动完成",
                "全流程",
                "一键设计",
                "auto design",
                "full pipeline",
                "complete design",
                "complete the two-stage",
            )
        ):
            return "auto_complete_gearbox", {}

        # 2. Modify parameter (must check before generic calculation/gear checks)
        if any(
            k in lower
            for k in ("改为", "修改", "调整", "变更", "设为", "change ", "modify ", "update ", "set ")
        ):
            updates = self._extract_parameter_updates(msg)
            if updates:
                return "modify_gearbox_parameter", updates

        # 3. Analyze documents
        if any(
            k in lower
            for k in ("分析", "指导书", "任务书", "解析文档", "analyze document", "parse document", "requirements")
        ):
            return "analyze_project_documents", {}

        # 4. Check gear strength
        if any(
            k in lower
            for k in ("齿轮强度", "接触强度", "弯曲强度", "校核齿轮", "gear strength", "fatigue check")
        ):
            return "check_gear_strength", {}

        # 5. Check assembly interference
        if any(
            k in lower
            for k in ("干涉", "碰撞", "interference", "collision")
        ):
            return "check_assembly_interference", {}

        # 6. 3D CAD generation
        if any(
            k in lower
            for k in ("三维模型", "3d模型", "3d model", "ug", "nx", "cad模型", "重新生成模型", "生成模型")
        ):
            return "generate_3d_model_ug_nx", {}

        # 7. Engineering drawings
        if any(
            k in lower
            for k in ("工程图", "二维图", "图纸", "dxf", "drawing")
        ):
            return "generate_engineering_drawings", {}

        # 8. Shaft FEM simulation
        if any(
            k in lower
            for k in ("仿真", "有限元", "轴挠度", "轴强度", "fem", "simulation", "shaft analysis")
        ):
            return "run_shaft_simulation", {}

        # 9. Report generation
        if any(
            k in lower
            for k in ("生成报告", "整理成报告", "设计说明书", "报告", "generate report", "report")
        ):
            return "generate_project_reports", {}

        # 10. Quality validation
        if any(
            k in lower
            for k in ("完整性", "质量验收", "验收", "质量检查", "validate", "validation", "completeness")
        ):
            return "run_quality_validation", {}

        # 11. Workflow plan
        if any(k in lower for k in ("工作流", "规划", "workflow", "plan")):
            return "build_workflow_plan", {}

        # 12. Run calculation explicitly
        if any(k in lower for k in ("计算", "calculate", "calculation")):
            return "run_gearbox_calculation", {}

        # Fallback: inspect project status
        return "inspect_project_status", {}

    def _run_tool_and_record(
        self,
        tool_name: str,
        project_id: str,
        tool_calls: list[dict[str, Any]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        try:
            result = self.registry.call_tool(tool_name, project_id, **kwargs)
            status = "ok" if result.get("success", True) else "error"
        except Exception as exc:
            result = {"success": False, "error": str(exc)}
            status = "error"

        tool_calls.append(
            {
                "tool": tool_name,
                "arguments": kwargs,
                "status": status,
                "summary": self._summarize_tool_result(tool_name, result),
            }
        )
        return result

    @staticmethod
    def _summarize_tool_result(tool_name: str, result: dict[str, Any]) -> str:
        if not result.get("success", True):
            return f"Failed: {result.get('error', 'unknown error')}"
        if tool_name == "analyze_project_documents":
            return (
                f"Analyzed {len(result.get('documents_analyzed', []))} document(s), "
                f"extracted {result.get('parameters_count', 0)} parameter(s)."
            )
        if tool_name == "run_gearbox_calculation":
            ver = (result.get("verification") or {}).get("passed")
            return f"Calculation v{result.get('version')} completed (verification passed={ver})."
        if tool_name == "modify_gearbox_parameter":
            return (
                f"Updated {result.get('updated_parameters')} -> "
                f"v{result.get('new_version')} (passed={(result.get('verification') or {}).get('passed')})."
            )
        if tool_name == "check_gear_strength":
            return f"Gear strength passed={result.get('overall_gear_strength_passed')}."
        if tool_name == "generate_3d_model_ug_nx":
            return (
                f"3D CAD finished (offline_mode={result.get('offline_mode')}, "
                f"artifacts={result.get('registered_artifacts_count', 0)})."
            )
        if tool_name == "check_assembly_interference":
            return f"Interference check complete (has_interference={result.get('has_interference')})."
        if tool_name == "generate_engineering_drawings":
            return f"Generated {len(result.get('registered_files', []))} drawing file(s)."
        if tool_name == "run_shaft_simulation":
            return f"Shaft FEM passed={result.get('passed')}."
        if tool_name == "generate_project_reports":
            return "Project reports generated."
        if tool_name == "run_quality_validation":
            return f"Quality validation overall_passed={result.get('overall_passed')}."
        return "Completed."

    def _format_reply(self, intent: str, tool_calls: list[dict[str, Any]], results: dict[str, Any]) -> str:
        lines: list[str] = []
        if intent == "auto_complete_gearbox":
            lines.append("已执行二级减速器全流程自动化设计与校核：")
        elif intent == "inspect_project_status":
            st = results.get("inspect_project_status", {})
            proj = st.get("project", {})
            lines.append(
                f"项目 `{proj.get('name', '')}` 当前状态：`{proj.get('status', '')}`，"
                f"文档数：{st.get('documents_count', 0)}，产物数：{st.get('artifacts_count', 0)}，"
                f"计算版本：{st.get('engineering_data_version')}。"
            )
            return "\n".join(lines)

        for tc in tool_calls:
            icon = "✅" if tc["status"] == "ok" else "⚠️"
            lines.append(f"- {icon} `{tc['tool']}`: {tc['summary']}")
        return "\n".join(lines)

    # ---------------- Public Entry ----------------
    def handle_message(self, project_id: str, message: str) -> dict[str, Any]:
        """Process a user message deterministically, execute tools, and persist chat history."""
        proj = self.db.get_project(project_id)
        if proj is None:
            raise ValueError(f"Project '{project_id}' not found.")

        self.db.add_agent_message(project_id, "user", message, tool_calls=[])

        intent, params = self._route_intent(message)
        tool_calls: list[dict[str, Any]] = []
        results: dict[str, Any] = {}

        if intent == "auto_complete_gearbox":
            docs = self.db.list_documents(project_id)
            if docs and self.db.get_engineering_data(project_id) is None:
                results["analyze_project_documents"] = self._run_tool_and_record(
                    "analyze_project_documents", project_id, tool_calls
                )
            calc_res = self._run_tool_and_record("run_gearbox_calculation", project_id, tool_calls)
            results["run_gearbox_calculation"] = calc_res
            if calc_res.get("success"):
                results["generate_3d_model_ug_nx"] = self._run_tool_and_record(
                    "generate_3d_model_ug_nx", project_id, tool_calls
                )
                results["generate_engineering_drawings"] = self._run_tool_and_record(
                    "generate_engineering_drawings", project_id, tool_calls
                )
                results["run_shaft_simulation"] = self._run_tool_and_record(
                    "run_shaft_simulation", project_id, tool_calls
                )
                results["generate_project_reports"] = self._run_tool_and_record(
                    "generate_project_reports", project_id, tool_calls
                )
                results["run_quality_validation"] = self._run_tool_and_record(
                    "run_quality_validation", project_id, tool_calls
                )
        else:
            results[intent] = self._run_tool_and_record(intent, project_id, tool_calls, **params)

        reply = self._format_reply(intent, tool_calls, results)
        self.db.add_agent_message(project_id, "assistant", reply, tool_calls=tool_calls)

        return {
            "project_id": project_id,
            "intent": intent,
            "reply": reply,
            "tool_calls": tool_calls,
            "results": results,
        }
