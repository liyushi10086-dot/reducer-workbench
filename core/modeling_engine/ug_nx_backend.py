"""Siemens NX 12.0 offline CAD backend using run_journal.exe and step214ug.exe."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from core.modeling_engine.base import CADBackend
from core.modeling_engine.mesh_pipeline import build_glb_and_previews

DEFAULT_RUN_JOURNAL = Path(r"E:\Program Files\Siemens\NX 12.0\NXBIN\run_journal.exe")
DEFAULT_STEP214_EXE = Path(r"E:\Program Files\Siemens\NX 12.0\STEP214UG\step214ug.exe")
DEFAULT_STEP214_DEF = Path(r"E:\Program Files\Siemens\NX 12.0\STEP214UG\ugstep214.def")
DEFAULT_TEMPLATE = Path(__file__).resolve().parent / "nx_gearbox_journal_template.py"

_STRIPPED_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "AZURE_OPENAI_API_KEY",
)


def build_offline_nx_env(extra_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Create a strictly offline subprocess environment for Siemens NX tools.

    Strips proxy and cloud API variables while preserving SPLM_LICENSE_SERVER,
    and sets AUTOLAB_ENGINEERING_OFFLINE=1 and UGII_DISABLE_ONLINE_HELP=1.
    """
    env = os.environ.copy()
    splm = env.get("SPLM_LICENSE_SERVER")
    for key in _STRIPPED_ENV_KEYS:
        env.pop(key, None)
    if splm is not None:
        env["SPLM_LICENSE_SERVER"] = splm
    env["AUTOLAB_ENGINEERING_OFFLINE"] = "1"
    env["UGII_DISABLE_ONLINE_HELP"] = "1"
    if extra_env:
        env.update(extra_env)
    return env


class UGNXBackend(CADBackend):
    """Offline Siemens NX 12.0 modeling backend."""

    backend_name: str = "ug_nx"

    def __init__(
        self,
        run_journal_exe: Union[str, Path] = DEFAULT_RUN_JOURNAL,
        step214_exe: Union[str, Path] = DEFAULT_STEP214_EXE,
        step214_def: Union[str, Path] = DEFAULT_STEP214_DEF,
        journal_template: Union[str, Path] = DEFAULT_TEMPLATE,
    ) -> None:
        self.run_journal_exe = Path(run_journal_exe)
        self.step214_exe = Path(step214_exe)
        self.step214_def = Path(step214_def)
        self.journal_template = Path(journal_template)

    def check_availability(self) -> Dict[str, Any]:
        journal_ok = self.run_journal_exe.exists()
        step_ok = self.step214_exe.exists()
        return {
            "available": journal_ok,
            "backend": self.backend_name,
            "run_journal_exe": str(self.run_journal_exe),
            "step214_exe": str(self.step214_exe),
            "step214_available": step_ok,
            "reason": "Siemens NX 12.0 run_journal.exe ready." if journal_ok else "run_journal.exe not found.",
        }

    def _run_step214_export(self, prt_path: Path, stp_path: Path, timeout_sec: int = 120) -> Dict[str, Any]:
        if stp_path.exists():
            stp_path.unlink()
        if not self.step214_exe.exists():
            return {"success": False, "error": f"step214ug.exe not found at {self.step214_exe}", "stdout": "", "stderr": ""}

        cmd = [
            str(self.step214_exe),
            str(prt_path),
            f"o={stp_path}",
            f"d={self.step214_def}",
        ]
        env = build_offline_nx_env()
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            env=env,
            cwd=str(prt_path.parent),
        )
        ok = proc.returncode == 0 and stp_path.exists() and stp_path.stat().st_size > 0
        return {
            "success": ok,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "stp_path": str(stp_path),
        }

    def build_gearbox_assembly(
        self,
        cad_spec: Dict[str, Any],
        output_dir: Union[str, Path],
        journal_path: Optional[Union[str, Path]] = None,
        timeout_sec: int = 300,
    ) -> Dict[str, Any]:
        avail = self.check_availability()
        if not avail["available"]:
            return {"success": False, "backend": self.backend_name, "error": avail["reason"]}

        out_dir = Path(output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        spec_path = out_dir / "gearbox_cad_spec.json"
        spec_path.write_text(json.dumps(cad_spec, indent=2), encoding="utf-8")

        script_path = Path(journal_path).resolve() if journal_path else self.journal_template
        env = build_offline_nx_env(
            {
                "AUTOLAB_CAD_SPEC": str(spec_path),
                "AUTOLAB_OUT_DIR": str(out_dir),
            }
        )

        proc = subprocess.run(
            [str(self.run_journal_exe), str(script_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            env=env,
            cwd=str(out_dir),
        )

        # Save NX journal log for full auditability
        nx_log_path = out_dir / "nx_journal.log"
        nx_log_path.write_text(
            f"EXIT_CODE: {proc.returncode}\n\n=== STDOUT ===\n{proc.stdout}\n\n=== STDERR ===\n{proc.stderr}\n",
            encoding="utf-8",
        )

        assembly_prt = out_dir / "gearbox_assembly.prt"
        if proc.returncode != 0 or not assembly_prt.exists() or assembly_prt.stat().st_size == 0:
            return {
                "success": False,
                "backend": self.backend_name,
                "returncode": proc.returncode,
                "error": "NX journal execution failed or gearbox_assembly.prt was not created.",
                "nx_stdout": proc.stdout,
                "nx_stderr": proc.stderr,
                "nx_log_path": str(nx_log_path),
            }

        audit = out_dir / "interference_report.json"
        check = subprocess.run([str(self.run_journal_exe), str(DEFAULT_TEMPLATE.with_name("nx_readback.py"))],
            cwd=str(out_dir), env=dict(env, NX_AUDIT=str(audit)), capture_output=True, timeout=timeout_sec)
        (out_dir / "readback.log").write_bytes(check.stdout + check.stderr)
        if check.returncode or not audit.exists():
            audit.write_text(json.dumps({"status":"UNVERIFIED","interference_count":None}),encoding="utf-8")
        # Export AP214 STEP file from assembly .prt
        stp_path = out_dir / "gearbox_assembly.stp"
        step_res = self._run_step214_export(assembly_prt, stp_path)

        # Build GLB + manifest + 3 preview PNGs from exported STLs
        mesh_res = build_glb_and_previews(out_dir)

        interference_path = out_dir / "interference_report.json"
        interference_data: Dict[str, Any] = {}
        if interference_path.exists():
            interference_data = json.loads(interference_path.read_text(encoding="utf-8"))

        prt_files = sorted(str(p) for p in out_dir.glob("*.prt") if p.stat().st_size > 0)
        stl_files = sorted(str(p) for p in out_dir.glob("*.stl") if p.stat().st_size > 0)

        return {
            "success": bool(step_res["success"] and Path(mesh_res["glb_path"]).stat().st_size > 0),
            "backend": self.backend_name,
            "output_dir": str(out_dir),
            "spec_path": str(spec_path),
            "journal_path": str(script_path),
            "assembly_prt": str(assembly_prt),
            "prt_files": prt_files,
            "stl_files": stl_files,
            "stp_path": str(stp_path),
            "step_export": step_res,
            "glb_path": mesh_res["glb_path"],
            "manifest_path": mesh_res["manifest_path"],
            "preview_images": mesh_res["preview_images"],
            "interference_report_path": str(interference_path),
            "interference_report": interference_data,
            "nx_log_path": str(nx_log_path),
            "nx_stdout": proc.stdout,
            "nx_stderr": proc.stderr,
        }

    def check_interference(
        self,
        assembly_path: Union[str, Path],
        **kwargs: Any,
    ) -> Dict[str, Any]:
        asm = Path(assembly_path)
        report_path = asm.parent / "interference_report.json"
        if not report_path.exists():
            return {"success": False, "error": f"interference_report.json not found near {asm}"}
        data = json.loads(report_path.read_text(encoding="utf-8"))
        data["success"] = True
        return data

    def export_formats(
        self,
        assembly_path: Union[str, Path],
        output_dir: Union[str, Path],
        formats: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        asm = Path(assembly_path)
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        requested = [f.lower().lstrip(".") for f in (formats or ["stp", "glb"])]
        exported: Dict[str, Any] = {}
        if "stp" in requested or "step" in requested:
            stp_path = out_dir / f"{asm.stem}.stp"
            exported["stp"] = self._run_step214_export(asm, stp_path)
        if "glb" in requested:
            exported["glb"] = build_glb_and_previews(out_dir)
        return {"success": True, "exported": exported}
