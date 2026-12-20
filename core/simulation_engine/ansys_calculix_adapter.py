"""ANSYS 22.1 and CalculiX (ccx) FEA solver adapter (never fabricates pass status)."""
from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.simulation_engine.base import SimulationAdapter, build_offline_env, write_solver_record


class AnsysCalculixAdapter(SimulationAdapter):
    """Adapter for detecting ANSYS 22.1 / CalculiX, writing solver decks, and optional execution."""

    solver_name = "ANSYS_22.1 / CalculiX"
    solver_version = "22.1"

    def __init__(
        self,
        ansys_dir: str | None = None,
        ccx_exe: str | None = None,
    ) -> None:
        self.ansys_dir = ansys_dir or os.environ.get("ANSYS221_DIR", "")
        self.ansys_exe = self._detect_ansys()
        self.ccx_exe = self._detect_ccx(ccx_exe)

    def _detect_ansys(self) -> Path | None:
        if not self.ansys_dir:
            return None
        base = Path(self.ansys_dir)
        candidates = [
            base / "bin" / "winx64" / "ANSYS221.exe",
            base / "bin" / "winx64" / "ansys221.exe",
            base / "bin" / "intel" / "ansys221.exe",
        ]
        for p in candidates:
            if p.exists():
                return p
        return None

    def _detect_ccx(self, explicit_path: str | None) -> Path | None:
        candidates: list[Path] = []
        if explicit_path:
            candidates.append(Path(explicit_path))
        for name in ("ccx", "ccx.exe"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
        for p in candidates:
            if p.exists():
                return p
        return None

    def available_solvers(self) -> dict[str, str | None]:
        return {
            "ansys_221": str(self.ansys_exe) if self.ansys_exe else None,
            "calculix_ccx": str(self.ccx_exe) if self.ccx_exe else None,
        }

    def prepare(self, inputs: dict[str, Any]) -> dict[str, Any]:
        out_dir = Path(inputs.get("output_dir", "generated/simulation/ansys_calculix"))
        out_dir.mkdir(parents=True, exist_ok=True)
        backend = str(inputs.get("backend", "ansys" if self.ansys_exe else "calculix")).lower()

        E_mpa = float(inputs.get("E_mpa", 206000.0))
        nu = float(inputs.get("nu", 0.3))
        load_n = float(inputs.get("load_n", 5000.0))

        if backend == "ansys":
            deck_path = out_dir / "shaft_static.mac"
            deck_content = (
                "! AutoLab Studio ANSYS APDL Deck\n"
                "/PREP7\n"
                f"MP,EX,1,{E_mpa}\n"
                f"MP,PRXY,1,{nu}\n"
                "ET,1,BEAM188\n"
                "SECTYPE,1,BEAM,CSOLID\n"
                "SECDATA,30.0\n"
                "N,1,0,0,0\n"
                "N,2,150,0,0\n"
                "N,3,300,0,0\n"
                "E,1,2\n"
                "E,2,3\n"
                "FINISH\n"
                "/SOLU\n"
                "D,1,UX,0,,,UY,UZ\n"
                "D,3,UY,0,,,UZ\n"
                f"F,2,FY,-{load_n}\n"
                "SOLVE\n"
                "FINISH\n"
            )
        else:
            deck_path = out_dir / "shaft_static.inp"
            deck_content = (
                "** AutoLab Studio CalculiX Input Deck\n"
                "*NODE, NSET=NALL\n"
                "1, 0.0, 0.0, 0.0\n"
                "2, 150.0, 0.0, 0.0\n"
                "3, 300.0, 0.0, 0.0\n"
                "*ELEMENT, TYPE=B31, ELSET=EALL\n"
                "1, 1, 2\n"
                "2, 2, 3\n"
                "*MATERIAL, NAME=STEEL\n"
                "*ELASTIC\n"
                f"{E_mpa}, {nu}\n"
                "*BEAM SECTION, ELSET=EALL, MATERIAL=STEEL, SECTION=CIRC\n"
                "30.0\n"
                "*BOUNDARY\n"
                "1, 1, 3, 0.0\n"
                "3, 2, 3, 0.0\n"
                "*STEP\n"
                "*STATIC\n"
                "*CLOAD\n"
                f"2, 2, -{load_n}\n"
                "*NODE PRINT, NSET=NALL\n"
                "U\n"
                "*END STEP\n"
            )

        deck_path.write_text(deck_content, encoding="utf-8")

        return {
            "inputs": dict(inputs),
            "output_dir": str(out_dir),
            "backend": backend,
            "deck_path": str(deck_path),
            "execute": bool(inputs.get("execute", False)),
            "timeout_s": int(inputs.get("timeout_s", 180)),
            "E_mpa": E_mpa,
            "nu": nu,
            "load_n": load_n,
        }

    def run(self, model: dict[str, Any]) -> dict[str, Any]:
        deck_path = Path(model["deck_path"])
        backend = model["backend"]
        executed_at = datetime.now(timezone.utc).isoformat()

        if not model.get("execute", False):
            return {
                "model": model,
                "executed": False,
                "converged": False,
                "returncode": None,
                "execution_log": [f"{backend} execution not requested (execute=False). Deck written to {deck_path}."],
                "output_files": [str(deck_path)],
                "executed_at": executed_at,
            }

        exe_path = self.ansys_exe if backend == "ansys" else self.ccx_exe
        if exe_path is None or not exe_path.exists():
            return {
                "model": model,
                "executed": False,
                "converged": False,
                "returncode": None,
                "execution_log": [f"Solver executable for '{backend}' not found."],
                "output_files": [str(deck_path)],
                "executed_at": executed_at,
            }

        if backend == "ansys":
            cmd = [str(exe_path), "-b", "-i", str(deck_path), "-o", str(deck_path.with_suffix(".out"))]
        else:
            cmd = [str(exe_path), str(deck_path.with_suffix(""))]

        proc = subprocess.run(
            cmd,
            cwd=str(deck_path.parent),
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
            "output_files": [str(deck_path)],
            "executed_at": executed_at,
        }

    def collect_results(self, result: dict[str, Any]) -> dict[str, Any]:
        out_dir = Path(result["model"]["output_dir"])
        summary = {
            "backend": result["model"]["backend"],
            "available_solvers": self.available_solvers(),
            "executed": result["executed"],
            "returncode": result["returncode"],
            "converged": result["converged"],
        }
        record_path = write_solver_record(
            out_dir / "solver_record.json",
            inputs=result["model"]["inputs"],
            solver_name=self.solver_name,
            solver_version=self.solver_version,
            mesh_params={"element_type": "BEAM188/B31", "elements": 2},
            boundary_conditions={"load_n": result["model"]["load_n"]},
            solver_settings={"E_mpa": result["model"]["E_mpa"], "nu": result["model"]["nu"]},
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
