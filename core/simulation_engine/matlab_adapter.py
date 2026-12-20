"""MATLAB R2024b simulation adapter (never fabricates pass status)."""
from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.simulation_engine.base import SimulationAdapter, build_offline_env, write_solver_record

DEFAULT_MATLAB_EXE = Path(r"E:\MATLAB R2024b(64bit)\bin\matlab.exe")


class MatlabAdapter(SimulationAdapter):
    """Adapter for preparing and optionally executing MATLAB -batch scripts."""

    solver_name = "MATLAB"
    solver_version = "R2024b"

    def __init__(self, matlab_exe: str | Path | None = None) -> None:
        self.matlab_exe = self._detect_matlab(matlab_exe)

    def _detect_matlab(self, explicit_path: str | Path | None) -> Path | None:
        candidates: list[Path] = []
        if explicit_path:
            candidates.append(Path(explicit_path))
        candidates.append(DEFAULT_MATLAB_EXE)
        which_exe = shutil.which("matlab") or shutil.which("matlab.exe")
        if which_exe:
            candidates.append(Path(which_exe))
        for p in candidates:
            if p.exists():
                return p
        return None

    def is_available(self) -> bool:
        return self.matlab_exe is not None and self.matlab_exe.exists()

    def prepare(self, inputs: dict[str, Any]) -> dict[str, Any]:
        out_dir = Path(inputs.get("output_dir", "generated/simulation/matlab"))
        out_dir.mkdir(parents=True, exist_ok=True)
        script_name = str(inputs.get("script_name", "autolab_sim.m"))
        script_path = out_dir / script_name

        m_code = inputs.get("matlab_code") or (
            "% AutoLab Studio generated MATLAB script\n"
            "disp('AutoLab MATLAB simulation started');\n"
            "t = linspace(0, 10, 200);\n"
            "y = 1 - exp(-t);\n"
            f"save('{str((out_dir / 'matlab_output.mat').as_posix())}', 't', 'y');\n"
            "disp('AutoLab MATLAB simulation completed');\n"
        )
        script_path.write_text(m_code, encoding="utf-8")

        return {
            "inputs": dict(inputs),
            "output_dir": str(out_dir),
            "script_path": str(script_path),
            "execute": bool(inputs.get("execute", False)),
            "timeout_s": int(inputs.get("timeout_s", 120)),
        }

    def run(self, model: dict[str, Any]) -> dict[str, Any]:
        script_path = Path(model["script_path"])
        executed_at = datetime.now(timezone.utc).isoformat()

        if not model.get("execute", False):
            return {
                "model": model,
                "executed": False,
                "converged": False,
                "returncode": None,
                "execution_log": ["MATLAB execution not requested (execute=False)."],
                "output_files": [str(script_path)],
                "executed_at": executed_at,
            }

        if not self.is_available():
            return {
                "model": model,
                "executed": False,
                "converged": False,
                "returncode": None,
                "execution_log": ["MATLAB executable not found."],
                "output_files": [str(script_path)],
                "executed_at": executed_at,
            }

        cmd = [
            str(self.matlab_exe),
            "-nosplash",
            "-nodesktop",
            "-batch",
            f"run('{str(script_path).replace(chr(92), '/')}')",
        ]
        proc = subprocess.run(
            cmd,
            env=build_offline_env(),
            capture_output=True,
            text=True,
            timeout=model["timeout_s"],
        )
        converged = proc.returncode == 0
        log = [f"Command: {' '.join(cmd)}", f"Return code: {proc.returncode}"]
        if proc.stdout:
            log.append(proc.stdout.strip())
        if proc.stderr:
            log.append(proc.stderr.strip())

        return {
            "model": model,
            "executed": True,
            "converged": converged,
            "returncode": proc.returncode,
            "execution_log": log,
            "output_files": [str(script_path)],
            "executed_at": executed_at,
        }

    def collect_results(self, result: dict[str, Any]) -> dict[str, Any]:
        out_dir = Path(result["model"]["output_dir"])
        summary = {
            "matlab_available": self.is_available(),
            "matlab_exe": str(self.matlab_exe) if self.matlab_exe else None,
            "executed": result["executed"],
            "returncode": result["returncode"],
            "converged": result["converged"],
        }
        record_path = write_solver_record(
            out_dir / "solver_record.json",
            inputs=result["model"]["inputs"],
            solver_name=self.solver_name,
            solver_version=self.solver_version,
            mesh_params={},
            boundary_conditions={},
            solver_settings={"batch_mode": True},
            execution_log=result["execution_log"],
            output_files=result["output_files"],
            summary=summary,
            converged=result["converged"],
            executed_at=result["executed_at"],
        )
        return {
            "summary": summary,
            "solver_record_path": str(record_path),
            "converged": result["converged"],
            "executed": result["executed"],
        }

    def validate(self, result: dict[str, Any]) -> dict[str, Any]:
        collected = result if "summary" in result else self.collect_results(result)
        passed = bool(collected["executed"]) and bool(collected["converged"])
        return {
            "passed": passed,
            "checks": {
                "solver_executed": bool(collected["executed"]),
                "solver_converged": bool(collected["converged"]),
            },
            "summary": collected["summary"],
            "solver_record_path": collected["solver_record_path"],
        }
