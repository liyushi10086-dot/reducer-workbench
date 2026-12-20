"""Codex CLI + Siemens NX 12.0 CAD orchestration with deterministic fallback."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from core.modeling_engine.ug_nx_backend import DEFAULT_TEMPLATE, UGNXBackend


def build_codex_prompt(
    cad_spec: Dict[str, Any],
    work_dir: Union[str, Path],
    error_context: Optional[str] = None,
) -> str:
    """Build an explicit strict-Python-3.6 NXOpen journal prompt for Codex CLI."""
    wdir = str(Path(work_dir).resolve())
    a1 = cad_spec.get("a1", 110.0)
    a2 = cad_spec.get("a2", 150.0)
    base_prompt = (
        f"You are generating a Siemens NX 12.0 NXOpen Python journal at '{wdir}/nx_gearbox_journal.py'.\n"
        f"CRITICAL CONSTRAINTS:\n"
        f"1. Siemens NX 12.0 embeds Python 3.6.5 (python36.dll). Use STRICT Python 3.6 syntax ONLY:\n"
        f"   - NO 'from __future__ import annotations'\n"
        f"   - NO walrus operator ':='\n"
        f"   - NO 'match' / 'case'\n"
        f"   - NO 'X | Y' union type annotations\n"
        f"   - NO '@dataclass'\n"
        f"2. Read '{wdir}/gearbox_cad_spec.json' (or env AUTOLAB_CAD_SPEC) and write all outputs to '{wdir}'.\n"
        f"3. Build all individual solid .prt files and per-part .stl files:\n"
        f"   - high_speed_shaft.prt, intermediate_shaft.prt, low_speed_shaft.prt\n"
        f"   - gear_z1.prt, gear_z2.prt, gear_z3.prt, gear_z4.prt\n"
        f"   - bearing_s1.prt, bearing_s2.prt, bearing_s3.prt\n"
        f"   - housing_base.prt, housing_cover.prt, end_caps.prt\n"
        f"4. Assemble into gearbox_assembly.prt at exact center distances X1=0, X2={a1}, X3={float(a1) + float(a2)}.\n"
        f"5. Write interference_report.json and assembly_placements.json.\n"
        f"6. You may adapt '{DEFAULT_TEMPLATE}' as your reference implementation.\n"
    )
    if error_context:
        base_prompt += (
            "\nPREVIOUS NX EXECUTION FAILED WITH ERROR:\n"
            f"{error_context[:1500]}\n"
            "Fix the Python 3.6 NXOpen journal so run_journal.exe exits with code 0.\n"
        )
    return base_prompt


def build_codex_command(
    prompt: str,
    work_dir: Union[str, Path],
    codex_exe: Optional[str] = None,
) -> List[str]:
    """Build the non-interactive Codex CLI command with mandatory --skip-git-repo-check."""
    del prompt  # Passed via stdin ('-') to avoid Windows cmd.exe multi-line truncation/hangs
    exe = codex_exe or shutil.which("codex") or "codex"
    return [
        exe,
        "exec",
        "--skip-git-repo-check",
        "--sandbox",
        "workspace-write",
        "-C",
        str(Path(work_dir).resolve()),
        "-",
    ]


class CodexCADOrchestrator:
    """Orchestrates CAD journal synthesis via Codex CLI + offline Siemens NX 12.0 execution."""

    def __init__(
        self,
        nx_backend: Optional[UGNXBackend] = None,
        codex_exe: Optional[str] = None,
        codex_timeout_sec: int = 35,
    ) -> None:
        self.nx_backend = nx_backend or UGNXBackend()
        self.codex_exe = codex_exe or shutil.which("codex")
        self.codex_timeout_sec = codex_timeout_sec

    def _invoke_codex(
        self,
        prompt: str,
        work_dir: Path,
    ) -> Dict[str, Any]:
        if not self.codex_exe:
            return {
                "invoked": False,
                "exit_code": None,
                "log": "codex CLI executable not found on PATH.",
                "timed_out": False,
            }
        cmd = build_codex_command(prompt, work_dir, codex_exe=self.codex_exe)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(work_dir),
        )
        try:
            stdout, stderr = proc.communicate(input=prompt, timeout=self.codex_timeout_sec)
            log_text = f"STDOUT:\n{stdout}\n\nSTDERR:\n{stderr}"
            return {
                "invoked": True,
                "exit_code": proc.returncode,
                "log": log_text,
                "timed_out": False,
            }
        except subprocess.TimeoutExpired:
            # Kill full process tree on Windows so no orphaned codex processes remain
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5,
                )
            except Exception:
                proc.kill()
            try:
                stdout, stderr = proc.communicate(timeout=2)
            except Exception:
                stdout, stderr = "", ""
            return {
                "invoked": True,
                "exit_code": -1,
                "log": f"Codex CLI timed out after {self.codex_timeout_sec}s.\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}",
                "timed_out": True,
            }
        except Exception as exc:
            try:
                proc.kill()
            except Exception:
                pass
            return {
                "invoked": False,
                "exit_code": -1,
                "log": f"Codex CLI invocation error: {exc}",
                "timed_out": False,
            }

    def run(
        self,
        cad_spec: Dict[str, Any],
        output_dir: Union[str, Path],
        mode: str = "ug_nx_codex",
    ) -> Dict[str, Any]:
        """Execute gearbox CAD modeling in `ug_nx_codex` or `ug_nx` mode."""
        out_dir = Path(output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        spec_path = out_dir / "gearbox_cad_spec.json"
        spec_path.write_text(json.dumps(cad_spec, indent=2), encoding="utf-8")

        codex_invoked = False
        codex_exit_code: Optional[int] = None
        codex_logs: List[str] = []
        fallback_used = False

        if mode == "ug_nx_codex":
            codex_journal = out_dir / "nx_gearbox_journal.py"
            prompt = build_codex_prompt(cad_spec, out_dir)
            c_res = self._invoke_codex(prompt, out_dir)
            codex_invoked = bool(c_res["invoked"])
            codex_exit_code = c_res["exit_code"]
            codex_logs.append(c_res["log"])

            if c_res["exit_code"] == 0 and codex_journal.exists() and codex_journal.stat().st_size > 0:
                nx_res = self.nx_backend.build_gearbox_assembly(
                    cad_spec, out_dir, journal_path=codex_journal
                )
                if not nx_res.get("success"):
                    # Up to 1 Codex repair attempt
                    err_ctx = nx_res.get("nx_stderr") or nx_res.get("nx_stdout") or nx_res.get("error", "")
                    repair_prompt = build_codex_prompt(cad_spec, out_dir, error_context=err_ctx)
                    r_res = self._invoke_codex(repair_prompt, out_dir)
                    codex_exit_code = r_res["exit_code"]
                    codex_logs.append("=== REPAIR ATTEMPT ===\n" + r_res["log"])
                    if r_res["exit_code"] == 0 and codex_journal.exists():
                        nx_res = self.nx_backend.build_gearbox_assembly(
                            cad_spec, out_dir, journal_path=codex_journal
                        )
                if nx_res.get("success"):
                    nx_res.update(
                        {
                            "mode": mode,
                            "codex_invoked": codex_invoked,
                            "codex_exit_code": codex_exit_code,
                            "codex_log": "\n".join(codex_logs),
                            "fallback_used": False,
                        }
                    )
                    return nx_res

            # Clean fallback to deterministic NXOpen template
            fallback_used = True

        nx_res = self.nx_backend.build_gearbox_assembly(cad_spec, out_dir)
        nx_res.update(
            {
                "mode": mode,
                "codex_invoked": codex_invoked,
                "codex_exit_code": codex_exit_code,
                "codex_log": "\n".join(codex_logs),
                "fallback_used": fallback_used,
            }
        )
        return nx_res
